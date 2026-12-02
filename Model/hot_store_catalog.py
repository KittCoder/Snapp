"""Bounded worker-local store indexes; Supabase remains the versioned source of truth."""
from collections import OrderedDict, deque
from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import copy_context
import os
import threading
from catalog_timing import timing


class HotStoreCatalogCache:
    def __init__(self, max_stores=None):
        self.max_stores = max_stores if max_stores is not None else int(os.getenv('MAX_HOT_STORES', '2'))
        if not 1 <= self.max_stores <= 3:
            raise ValueError('MAX_HOT_STORES must be between 1 and 3')
        self.values = OrderedDict()
        self.pending = {}
        self.warm_jobs = {}
        self.lock = threading.RLock()
        self.load_lock = threading.Lock()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='store-warm')

    @staticmethod
    def key(catalog):
        from supabase_store_catalog import FEATURE_VERSION
        return (catalog.metadata.id, catalog.metadata.inventory_version, FEATURE_VERSION,
                catalog.version_id, catalog.feature_version, catalog.override_hash)

    def is_hot(self, catalog):
        with self.lock:
            return self.key(catalog) in self.values

    def get(self, catalog):
        key = self.key(catalog)
        with self.lock:
            if key in self.values:
                self.values.move_to_end(key)
                return self.values[key]
            future = self.pending.get(key)
            owner = future is None
            if owner:
                future = self.pending[key] = Future()
        if not owner:
            return future.result()
        try:
            # Only one full inventory can be under construction at a time.
            with self.load_lock:
                with self.lock:
                    # Remove obsolete snapshots of this store and evict BEFORE loading.
                    for old in list(self.values):
                        if old[0] == key[0]:
                            del self.values[old]
                    while len(self.values) >= self.max_stores:
                        self.values.popitem(last=False)
                with timing('hot_store_load'):
                    value = self.load(catalog)
                with self.lock:
                    self.values[key] = value
                future.set_result(value)
            return value
        except BaseException as exc:
            future.set_exception(exc)
            raise
        finally:
            with self.lock:
                self.pending.pop(key, None)

    def warm(self, catalog):
        key = self.key(catalog)
        with self.lock:
            if key in self.values:
                self.values.move_to_end(key)
                return 'hot'
            if key not in self.warm_jobs:
                job = self.executor.submit(self.get, catalog)
                self.warm_jobs[key] = job
                def finished(future):
                    # Consume the failure; pricing can retry and logs keep provider details safe.
                    try:
                        future.result()
                    except Exception as exc:
                        from catalog_diagnostics import log_catalog_error
                        log_catalog_error(exc, 'store_background_warm')
                    with self.lock:
                        self.warm_jobs.pop(key, None)
                job.add_done_callback(finished)
            return 'warming'

    @staticmethod
    def load(catalog):
        from supabase_store_catalog import RequestCatalog, CatalogUnavailable, FEATURE_VERSION
        if not catalog.current():
            raise CatalogUnavailable('Inventory changed before store load')
        rows = []
        seen = set()
        page_size = 900
        page_workers = 4
        product_count = catalog.metadata.product_count

        rebuild_identities = catalog.feature_version != FEATURE_VERSION
        source_keys = ('source_url', 'availability', 'retailer', 'store_id')
        fields = ['feature_json', 'source_position']
        if not rebuild_identities:
            fields.append('identity_json')
        fields.extend(f'{key}:source_json->{key}' for key in source_keys)
        weight_keys = ('product_pricing_type', 'unit_of_measurement', 'minimum_quantity',
                       'quantity_increment', 'maximum_quantity')
        if catalog.metadata.retailer == 'ctown':
            fields.append('price_basis')
            fields.extend(f'{key}:source_json->source_metadata->{key}' for key in weight_keys)

        def read_page(offset):
            page = catalog.gateway.select('store_products', {
                'select': ','.join(fields),
                'store_id': 'eq.' + catalog.metadata.id,
                'inventory_version_id': 'eq.' + catalog.version_id,
                'order': 'source_position.asc', 'offset': offset, 'limit': page_size})
            if not isinstance(page, list) or len(page) != min(page_size, product_count - offset):
                raise CatalogUnavailable('Bulk inventory count differs from verified version')
            return page

        # Refill the bounded window as pages are consumed, preserving source order.
        offsets = iter(range(0, product_count + 1, page_size))
        with ThreadPoolExecutor(max_workers=page_workers, thread_name_prefix='store-page') as pages:
            def submit(offset):
                return pages.submit(copy_context().run, read_page, offset)

            pending = deque(submit(offset) for _, offset in zip(range(page_workers), offsets))
            while pending:
                page = pending.popleft().result()
                offset = next(offsets, None)
                if offset is not None:
                    pending.append(submit(offset))
                for row in page:
                    feature = row['feature_json']
                    pid = feature.get('product_id')
                    source = row.get('source_json', row)
                    if not isinstance(pid, str) or not pid or pid in seen:
                        raise CatalogUnavailable('Duplicate or missing bulk product ID')
                    if catalog.metadata.retailer == 'ctown' and (
                            source.get('retailer') != 'ctown' or
                            source.get('store_id') != catalog.metadata.store_id):
                        raise CatalogUnavailable('Cross-store bulk inventory rejected')
                    seen.add(pid)
                    public = {key: source.get(key) for key in source_keys}
                    if catalog.metadata.retailer == 'ctown':
                        public['price_basis'] = source.get('price_basis')
                        public['source_metadata'] = source.get('source_metadata') or {key: source.get(key) for key in weight_keys}
                    record = {'feature_json': feature, 'source_position': row['source_position'],
                              'source_json': public}
                    if not rebuild_identities:
                        record['identity_json'] = row['identity_json']
                    rows.append(record)
        if len(rows) != catalog.metadata.product_count:
            raise CatalogUnavailable('Bulk inventory count differs from verified version')
        if not catalog.current():
            raise CatalogUnavailable('Inventory changed during store load')
        prepared = RequestCatalog(catalog.metadata, rows, rebuild_identities=rebuild_identities)
        # Build lookup maps once, before the store is advertised as hot.
        service = prepared.builder().match_service
        _ = service.feature_by_id
        _ = service.retriever.lexical_docs
        _ = service.identity_catalog
        return prepared

    def close(self):
        self.executor.shutdown(wait=True)
