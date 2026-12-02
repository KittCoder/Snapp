const {test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const c={window:{},Intl};vm.runInNewContext(fs.readFileSync('Web/quantity_display.js','utf8'),c);const format=c.window.SNAPP_FORMAT_QUANTITY;
test('calculation units display as familiar kitchen measures without changing the source',()=>{
 for(const [q,unit,expected] of [[236.588,'milliliter','1 cup'],[118.294,'milliliter','1/2 cup'],[1.2322291666666667,'milliliter','1/4 teaspoon'],[4.928916666666667,'milliliter','1 teaspoon'],[4,'egg','4 eggs'],[1,'egg','1 egg']]){
  const original={quantity:q,unit};assert.equal(format(original),expected);assert.equal(original.quantity,q);
 }
});
test('purchase text distinguishes packages, variable weight and unpriced listings',()=>{
 const purchase=c.window.SNAPP_FORMAT_STORE_PURCHASE;
 assert.equal(purchase({checkout_cost:7,packages_needed:2,deal:{package_price:3.5}}),'2 packages × $3.50 · $7.00 checkout');
 assert.equal(purchase({checkout_cost:1,purchase_weight:{quantity:.25,unit:'pound'},catalog_price:'$4.00 /lb'}),'About 1/4 pound at $4.00 /lb · $1.00 checkout');
 assert.equal(purchase({checkout_cost:null,catalog_price:'99¢'}),'Listed at 99¢ · Checkout estimate unavailable');
});
