const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {performance}=require('node:perf_hooks');
const read=name=>fs.readFileSync(`${__dirname}/../${name}`,'utf8');
function setup(cached,network,bundled){
 const values=new Map(cached?[['snapp:stores:v1',JSON.stringify(cached)]]:[]),requests=[];
 const context=vm.createContext({window:{SNAPP_KEY_FOOD_LOCATIONS:bundled},console,Date,Set,localStorage:{getItem:k=>values.get(k)||null,setItem:(k,v)=>values.set(k,v)},document:{getElementById:()=>null},getApiEndpoints:p=>[p],fetch:async url=>{requests.push(url);return {ok:true,json:async()=>({stores:await network()})};}});
 for(const name of ['nyc_zip_centroids.js','store_registry.js','store_locator.js'])vm.runInContext(read(name),context);
 return {context,api:context.window.SNAPP_STORES,rank:context.window.SNAPP_RANK_STORES,requests,values};
}
const stores=Array.from({length:12},(_,i)=>({id:`ctown:${i}`,store_name:'CTown Supermarkets',retailer:'ctown',product_count:3,latitude:40.7+i/100,longitude:-73.94,borough:'Brooklyn',zip_code:'11211'})).concat({id:'morton-williams',store_name:'Morton Williams',retailer:'morton_williams',product_count:3}).concat(Array.from({length:22},(_,i)=>({id:`food_bazaar:${i}`,store_name:'Food Bazaar',retailer:'food_bazaar',address:`${i+1} Test Street`,borough:'Bronx',zip_code:'10451',product_count:3,latitude:40.82,longitude:-73.92})));
test('one shared registry fetch for all retailers, no requests on ZIP ranking',async()=>{
 const s=setup(null,async()=>stores);await Promise.all([s.api.load(),s.api.load()]);await s.api.load();
 assert.equal(s.api.stores.length,stores.length);assert.equal(s.api.stores.filter(v=>v.retailer==='ctown').length,12);
 for(const zip of ['11211','10032','11102','10458','10304','90210','abc','']){assert.equal(s.rank(s.api.stores,zip).length,stores.length);}
 assert.deepEqual(s.requests,['/api/stores']);
 assert.equal(s.api.stores[12].id,'morton-williams');
});
test('cached stores render synchronously while refresh is pending, refresh deduplicates and strips internals',async()=>{
 let finish;const network=new Promise(resolve=>finish=resolve);const s=setup({time:Date.now(),stores:[stores[0]]},()=>network);
 let rendered;s.api.subscribe(rows=>rendered=rows);assert.equal(rendered.length,1);
 const pending=s.api.load();assert.equal(rendered.length,1);
 await Promise.resolve();await Promise.resolve();finish([{...stores[0],inventory_version:'verified-v3',catalog_path:'/private/catalog.json',feature_json:{}},...stores.slice(1),stores[0]]);await pending;assert.equal(rendered.length,stores.length);assert.equal(rendered[0].inventory_version,'verified-v3');assert.equal(rendered[0].catalog_path,undefined);assert.equal(rendered[0].feature_json,undefined);
});
test('expired cache discarded, network failure preserves fresh cache and selection is untouched',async()=>{
 const old=setup({time:Date.now()-21*60*1000,stores},async()=>{throw Error('offline');});assert.equal(old.api.stores.length,0);await old.api.load();
 const fresh=setup({time:Date.now(),stores},async()=>{throw Error('offline');});await fresh.api.load();assert.equal(fresh.api.stores.length,stores.length);
});
test('deterministic nearest ordering changes immediately, unlocated catalog remains last',()=>{
 const s=setup(null,async()=>stores), rows=[{id:'brooklyn',latitude:40.71,longitude:-73.95},{id:'bronx',latitude:40.86,longitude:-73.89},{id:'unknown',latitude:null,longitude:null}];
 assert.equal(s.rank(rows,'11211')[0].id,'brooklyn');assert.equal(s.rank(rows,'10458')[0].id,'bronx');assert.equal(s.rank(rows,'10458')[2].distance_miles,null);
 assert.deepEqual(s.rank(rows,'11211'),s.rank(rows,'11211'));
 for(const zip of ['11211','10032','11102','10458','10304'])assert.ok(s.rank(rows,zip)[0].distance_miles>=0,zip);
 const start=performance.now();for(let i=0;i<10000;i++)s.rank(stores,'11211');const ms=(performance.now()-start)/10000;console.log(`${stores.length}-store ZIP ranking: ${ms.toFixed(4)} ms average`);assert.ok(ms<5);
});
test('selection uses backend ID; ZIP input performs no fetch, comparison or geocoding',()=>{
 const source=read('store_locator.js');assert.match(source,/button.value=store.id/);assert.match(source,/select\(store.id\)/);assert.doesNotMatch(source,/type='checkbox'/);assert.doesNotMatch(source,/fetch\(|\/api\/shopping\/compare|geolocation|geocod/i);
});
class Element {
 constructor(tag){this.tag=tag;this.children=[];this.listeners={};this.value='';this.classList={toggle(){}};}
 append(...nodes){this.children.push(...nodes);} replaceChildren(...nodes){this.children=nodes;}
 setAttribute(){} addEventListener(event,fn){this.listeners[event]=fn;}
}
test('a bundled Key Food location is selectable even when the live registry omits it',async()=>{
 const keyFood={id:'key_food:1766',retailer:'key_food',store_name:'Key Food',address:'256 E. 167th St.',latitude:40.82933,longitude:-73.908134,product_count:10,catalog_file:"1766.json?v=abc"};
 const s=setup(null,async()=>stores,[keyFood]);const ids=['my-store-form','my-zip-code','my-store-results','my-store-status','my-store-start','my-store-map','my-store-source','selected-store-list'];
 const nodes=Object.fromEntries(ids.map(id=>[id,new Element('div')])),events={};
 s.context.document={getElementById:id=>nodes[id],createElement:tag=>new Element(tag),addEventListener:(name,fn)=>events[name]=fn,dispatchEvent:event=>events[event.type]?.(event)};
 s.context.Event=class{constructor(type){this.type=type;}};
 s.context.window.SNAPP_ACTIVE_STORE={id:null,select(id){this.id=id;s.values.set('snapp:active-store:v1',id);events['snapp:active-store']();}};
 await s.api.load();
 assert.equal(s.api.stores.find(row=>row.id===keyFood.id).inventory_version,'abc');
 vm.runInContext(read('store_locator.js'),s.context);
 const list=nodes['my-store-results'];
 assert.equal(list.children.length,0);
 const input=nodes['my-zip-code'];input.value='10456';input.listeners.input();
 assert.match(nodes['my-store-status'].textContent,/Stores near 10456/);
 assert.equal(list.children.length,24);
 const action=list.children[0].children.at(-1);
 assert.equal(list.children[0].children.filter(node=>node.tag==='button').length,1);
 assert.equal(action.disabled,false);
 assert.equal(list.children.filter(card=>card.children.some(button=>button.value===keyFood.id)).length,1);
 assert.equal(action.value,keyFood.id);
 assert.equal(list.children[0].children[0].children[0].children[0].src,'assets/stores/key-food.svg');
 action.listeners.click();
 assert.equal(s.context.window.SNAPP_ACTIVE_STORE.id,keyFood.id);
 assert.match(nodes['selected-store-list'].children[0].children.at(-2).textContent,/recipe estimates/);
 assert.match(nodes['selected-store-list'].children[0].children.at(-1).textContent,/Many Key Food locations have limited inventories/);
 input.value='11211';input.listeners.input();
 const first=list.children[0].children.at(-1);
 first.listeners.click();
 assert.equal(s.context.window.SNAPP_ACTIVE_STORE.id,first.value);
 assert.match(nodes['selected-store-list'].children[0].children.at(-1).textContent,/Many C-Town locations have limited inventories/);
 input.value='90210';input.listeners.input();
 assert.match(nodes['my-store-status'].textContent,/outside/);
 assert.equal(list.children.length,0);
 assert.deepEqual(s.requests,['/api/stores']);
});
