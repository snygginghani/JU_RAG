const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

function harness() {
  class Element {
    constructor(tag) {this.tagName=tag;this.children=[];this.attrs={};this.listeners={};this.isConnected=true;this.className='';this.textContent='';}
    append(...nodes) {for(const n of nodes){n.parent=this;this.children.push(n);}}
    appendChild(n){this.append(n);}
    setAttribute(k,v){this.attrs[k]=v;}
    removeAttribute(k){delete this.attrs[k];delete this[k];}
    addEventListener(k,fn){this.listeners[k]=fn;}
    querySelector(selector){const cls=selector.slice(1);for(const n of this.children){if(n.className.split(' ').includes(cls))return n;const child=n.querySelector(selector);if(child)return child;}return null;}
    remove(){this.parent.children=this.parent.children.filter(n=>n!==this);this.isConnected=false;}
    showModal(){this.open=true;}
    close(){this.open=false;this.listeners.close?.();}
    click(){if(!this.disabled)this.listeners.click?.({target:this});}
    getBoundingClientRect(){return {left:0,right:800,top:0,bottom:600};}
  }
  const document={documentElement:{lang:'ar'},body:new Element('body'),createElement:tag=>new Element(tag)};
  const window={};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../app/web/static/js/forms.js'),'utf8'),{document,window,Intl,Map,Number,Math});
  return {document,api:window.JUForms,bubble:new Element('div')};
}
const file={id:'example',url:'/api/forms/example',download_url:'/api/forms/example?download=1',title_ar:'نموذج تجريبي',title_en:'Example form',kind:'form',pages:2,size_bytes:2048};

test('cards deduplicate documents and reject arbitrary URLs',()=>{
  const h=harness();h.api.render(h.bubble,[file,file,{...file,id:'evil',url:'javascript:alert(1)'}]);
  assert.equal(h.bubble.querySelector('.pdf-attachments').children.length,2);
  assert.equal(h.bubble.querySelector('.pdf-file-name').textContent,'نموذج تجريبي');
  assert.equal(h.bubble.querySelector('.pdf-file-actions').children[1].href,file.download_url);
});
test('untrusted titles remain plain text and language changes update existing cards',()=>{
  const h=harness();h.api.render(h.bubble,[{...file,title_ar:'<img onerror=evil()>نموذج'}]);
  const title=h.bubble.querySelector('.pdf-file-name');
  assert.equal(title.textContent,'<img onerror=evil()>نموذج');assert.equal(title.innerHTML,undefined);
  h.document.documentElement.lang='en';h.api.refresh();
  assert.equal(h.bubble.querySelector('.pdf-file-name').textContent,'Example form');
  assert.equal(h.bubble.children.length,1);
});
test('preview supports bounded paging, errors, and releases the image on close',()=>{
  const h=harness();h.api.render(h.bubble,[file]);h.bubble.querySelector('.pdf-file-actions').children[0].click();
  const dialog=h.document.body.children[0], image=dialog.querySelector('.pdf-preview-page'),pager=dialog.querySelector('.pdf-pager');
  assert.equal(dialog.open,true);assert.equal(image.src,'/api/forms/example/pages/1.png');assert.equal(pager.children[0].disabled,true);
  pager.children[2].click();assert.equal(image.src,'/api/forms/example/pages/2.png');assert.equal(pager.children[2].disabled,true);
  pager.children[2].click();assert.equal(image.src,'/api/forms/example/pages/2.png');
  image.listeners.error();assert.match(dialog.querySelector('.pdf-preview-status').textContent,/تعذّرت/);
  h.api.clear();assert.equal(dialog.open,false);assert.equal(image.src,undefined);
});
