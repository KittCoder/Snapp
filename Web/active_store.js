/* Canonical active store and request-scoped basket. Backend owns all price caching. */
(() => {
  'use strict';
  let accountId=null,id=null,result=null,sequence=0,controller=null,status="idle";
  const storageKey=()=>`snapp:active-store:v2:${accountId}`;
  const node=(tag,text)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;return n;};
  const cache=new Map();let pending=null,currentKey=null;
  const list=document.getElementById('shopping-list');
  const header=node('section');header.className='active-shopping-store';header.setAttribute('aria-live','polite');
  if(list)list.before(header);
  function paint(message){
    header.replaceChildren();
    const store=window.SNAPP_STORES.stores.find(s=>s.id===id);
    const name=store?.retailer==='food_bazaar'?'Food Bazaar':store?.retailer==='ctown'?'C-Town':store?.store_name||'Select a store';
    const badge=node('span',store?.retailer==='food_bazaar'?'FB':store?.retailer==='ctown'?'C':store?.retailer==='key_food'?'KF':'MW');badge.className='retailer-badge';
    const change=node('button','Change store');change.type='button';change.addEventListener('click',()=>showPanel('my'));
    header.append(badge,node('strong',`Shopping at ${name}${store?.address?' — '+store.address:''}`),change);
    if(store?.retailer==='key_food'&&result)message='Prices from this catalog snapshot. Stock is unverified.';
    if(message)header.append(node('p',message));
    if(result){
      const amount=new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'}).format(result.complete?result.basket_total:result.checkout_total_known);
      const total=node('p',result.complete?`Estimated checkout: ${amount}`:result.checkout_total_known>0?`Partial basket — ${amount} of known items`:'No reliable checkout estimate yet');total.className='checkout-summary-total';header.append(total);
      const group=(title,values)=>{if(!values?.length)return;const section=node('section');section.className='shopping-support-group';section.append(node('h4',title));const ul=node('ul');for(const value of values)ul.append(node('li',value));section.append(ul);header.append(section);};
      group('Pantry / already have',result.pantry_items);
      group('Cooking supplies — not included in food total',result.recipe_supplies);
      const reasons={
        NO_SAFE_MATCH:'No suitable product match',
        MISSING_RECIPE_QUANTITY:'Recipe quantity or unit is missing',
        QUANTITY_CONVERSION_UNAVAILABLE:'Package quantity cannot be compared',
        PACKAGE_SIZE_UNAVAILABLE:'Package size is missing or uncertain',
        UNKNOWN_COST:'Price could not be verified',
      };
      const listingOnly=result.catalog_scope==='partial_listings';
      const unresolved=result.unknown_cost_items;
      group(listingOnly?'Unpriced ingredients':'Unavailable / could not price',(unresolved||[]).map(item=>{
        const ingredients=item.ingredients.join(', ');
        const reason=reasons[item.detail||item.reason];
        return reason ? `${ingredients} — ${reason}` : ingredients;
      }));
    }
    if(typeof renderShoppingList==='function')renderShoppingList(true);
    if(typeof renderBudget==='function')renderBudget();
  }
  function recipes(){
    return scheduledMeals.map(window.SNAPP_RECIPE_REQUIREMENTS);
  }
  function refresh(force=false){
    const storeId=id,basket=recipes();
    const pantry=typeof pantryItems==='undefined'?[]:pantryItems.map(({name,quantity})=>({name,quantity}));
    const inventory=window.SNAPP_STORES.stores.find(s=>s.id===storeId)?.inventory_version;
    const requestKey=JSON.stringify({storeId,inventory,basket,pantry});
    if(!force&&pending?.key===requestKey)return pending.promise;
    const saved=cache.get(requestKey);
    const single=!force&&basket.length===1?window.SNAPP_RECIPE_PRICES?.peek(basket[0]):null;
    if(!force&&((saved&&Date.now()-saved.time<120000)||single)){
      ++sequence;controller?.abort();pending=null;currentKey=requestKey;
      result=single||saved.result;status='ready';paint('Prices from your active store.');return Promise.resolve();
    }
    const version=++sequence;controller?.abort();controller=new AbortController();
    if(currentKey!==requestKey)result=null;
    currentKey=requestKey;
    if(!storeId||!basket.length){result=null;status='idle';paint(storeId?'Add recipes to price your basket.':'Choose your shopping store to see prices.');return Promise.resolve();}
    status='loading';paint(storeId.startsWith('key_food:')?'Checking catalog prices at your store…':'Updating prices for your store…');
    const promise=(async()=>{
      try{
        const data=await window.SNAPP_PRICE_REQUEST('/api/shopping/compare',{store_ids:[storeId],recipes:basket,
          ...(typeof pantryItems!=='undefined'?{pantry_items:pantry}:{})},controller.signal);
        if(version!==sequence||id!==storeId)return;
        const priced=data?.stores?.find(s=>s.id===storeId);
        if(!priced||data.stores.length!==1)throw new Error('Store mismatch');
        result={...priced,basket_id:data.basket_id,versions:data.versions};status='ready';
        cache.set(requestKey,{time:Date.now(),result});while(cache.size>16)cache.delete(cache.keys().next().value);
        paint('Prices from your active store. Recipe quantities adjusted for servings and pantry. Fees and taxes excluded.');
      }catch(_){if(version===sequence){status='error';paint('Price temporarily unavailable');const retry=node('button','Retry');retry.type='button';retry.addEventListener('click',()=>refresh(true));header.append(retry);}}
      finally{if(pending?.key===requestKey&&version===sequence)pending=null;}
    })();
    pending={key:requestKey,promise};return promise;
  }
  function announce(){document.dispatchEvent(new Event('snapp:active-store'));}
  function setAccount(next){
    if(next===accountId)return;
    accountId=next;
    ++sequence;controller?.abort();pending=null;currentKey=null;cache.clear();
    id=null;result=null;status='idle';
    if(accountId){try{id=localStorage.getItem(storageKey())||null;}catch(_){}}
    syncRegistry(window.SNAPP_STORES.stores);
    announce();
  }
  window.SNAPP_ACTIVE_STORE={get accountId(){return accountId;},get id(){return id;},get result(){return result;},get status(){return status;},refresh:()=>refresh(true),setAccount,
    select(next){if(!accountId||!window.SNAPP_STORES.stores.some(s=>s.id===next))return;id=next;result=null;try{localStorage.setItem(storageKey(),id);}catch(_){}announce();return refresh(false);},
    items(){if(!result||result.id!==id)return [];return result.product_selections.map((p,index)=>({...p,store_id:id,store_name:result.store_name,inventory_version:result.inventory_version,package_price:p.deal?.package_price,cost_known:p.checkout_cost!=null,id:`${id}:${p.product_id}:${index}`,name:p.display_name||p.ingredients[0],requestedIngredient:p.display_name||p.ingredients[0],productName:p.product_name,pantryName:p.pantry_transfer?.name || (p.ingredients?.[0]||p.display_name||'').replace(/^\s*\d+(?:\.\d+)?(?:\s+\d+\/\d+|\/\d+)?\s*(?:(?:fluid ounces?|fl oz|ounces?|oz|pounds?|lbs?|grams?|g|milliliters?|ml|liters?|cups?|tablespoons?|teaspoons?|count|each|slices?|cloves?)\b\s*)?/i,''),pantryQuantity:p.pantry_transfer?.quantity || (p.total_required?.quantity!=null?`${p.total_required.quantity} ${p.total_required.unit||''}`:null),quantity:p.total_required?.quantity!=null?(window.SNAPP_FORMAT_QUANTITY?.(p.total_required)||`${p.total_required.quantity} ${p.total_required.unit||''}`):p.packages_needed==null?'Quantity unverified':`${p.packages_needed} package(s)`,dishName:'Scheduled meals',category:'Other',deal:p.deal}));}
  };
  document.addEventListener('snapp:shopping-changed',()=>refresh(false));
  function syncRegistry(stores){
    if(id&&stores.some(s=>s.id===id)&&!currentKey){refresh();return;}
    paint();
  }
  window.SNAPP_STORES.subscribe(syncRegistry);
  if(typeof currentUser!=='undefined'&&currentUser?.id)setAccount(currentUser.id);
})();
