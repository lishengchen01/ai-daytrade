const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const html=fs.readFileSync('index.html','utf8');
const script=html.match(/<script id="app-pages-script">([\s\S]*?)<\/script>/)[1];
function node(hidden=false){return {hidden,attributes:{},handlers:{},setAttribute(k,v){this.attributes[k]=v},addEventListener(k,f){this.handlers[k]=f}}}
const h=node(),e=node(),home=node(),etf=node(true);
const nodes={'page-home':home,'page-etf':etf,'page-home-button':h,'page-etf-button':e};
let scrolls=0;
vm.runInNewContext(script,{document:{getElementById:id=>nodes[id]},window:{scrollTo(){scrolls++}}});
assert.equal(home.hidden,false);assert.equal(etf.hidden,true);
e.handlers.click();assert.equal(home.hidden,true);assert.equal(etf.hidden,false);
assert.equal(e.attributes['aria-pressed'],'true');assert.equal(h.attributes['aria-pressed'],'false');
h.handlers.click();assert.equal(home.hidden,false);assert.equal(etf.hidden,true);
assert.equal(h.attributes['aria-pressed'],'true');assert.equal(e.attributes['aria-pressed'],'false');
assert.equal(scrolls,2);
console.log('ETF page switch passed; no network or storage dependencies');
