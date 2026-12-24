const $ = id => document.getElementById(id);
const money = (n, currency) => {
  if (n===null || n===undefined) return '—';
  if (!currency) return `${n} (unknown currency)`;
  try { return new Intl.NumberFormat('en', {style:'currency', currency, currencyDisplay:'code'}).format(n); }
  catch { return `${currency} ${n}`; }
};
// All supported amounts use at most four decimal places. Aggregate exactly in fixed-point BigInt.
function units(value) {
  const [whole, fraction='']=String(value).split('.');
  return BigInt(whole)*10000n+BigInt(fraction.padEnd(4,'0').slice(0,4));
}
function amountFromUnits(value){return `${value/10000n}.${String(value%10000n).padStart(4,'0')}`;}

function status(message, error=false) {
  let el=$('status'); if(!el){el=document.createElement('p');el.id='status';(document.querySelector('main')||document.body).prepend(el);} el.textContent=message; el.hidden=!message; el.classList.toggle('error',error);
}
async function api(path, options) {
  const response=await fetch(path,{...options,headers:{...options?.headers,'X-Smart-Expense':'1'}});
  if(!response.ok){let message=`HTTP ${response.status}`;try{const data=await response.json();if(typeof data.detail==='string')message=data.detail;}catch{}throw new Error(message);}
  return response.json();
}
function button(text, handler, style='secondary') {
  const b=document.createElement('button'); b.type='button'; b.textContent=text; b.className=style; b.addEventListener('click',handler); return b;
}
function table(target, data, actions) {
  target.replaceChildren(); if(!data.length){target.textContent='No expenses yet.';return;}
  const wrap=document.createElement('div');wrap.className='tablewrap';const t=document.createElement('table');const head=t.createTHead().insertRow();
  const headers=['Date','Vendor','Category','Amount'];if(actions)headers.push('Actions');
  headers.forEach(s=>{const th=document.createElement('th');th.textContent=s;head.append(th);});
  const body=t.createTBody();data.forEach(r=>{const row=body.insertRow();[r.date,r.vendor_name,r.expense_category,money(r.total_amount,r.currency)].forEach(s=>row.insertCell().textContent=s);
    if(actions){const cell=row.insertCell();cell.className='actions';if(r.receipt_key){const a=document.createElement('a');a.href=`/api/expenses/${encodeURIComponent(r.expense_id)}/receipt`;a.target='_blank';a.rel='noopener';a.textContent='Receipt';cell.append(a);}cell.append(button('Edit',()=>actions.edit(r)),button('Delete',()=>actions.remove(r),'danger'));}
  });wrap.append(t);target.append(wrap);
}
function bars(target, entries, denominator, currency) {
  target.replaceChildren();if(!entries.length){target.textContent='No spending in this period.';return;}
  entries.forEach(([name,value])=>{const row=document.createElement('div');row.className='barrow';const label=document.createElement('span');label.textContent=name;const track=document.createElement('div');track.className='track';const fill=document.createElement('div');fill.className='fill';fill.style.width=`${denominator?Number(value*10000n/denominator)/100:0}%`;track.append(fill);const amount=document.createElement('span');amount.textContent=money(amountFromUnits(value),currency);row.append(label,track,amount);target.append(row);});
}
function grouped(rows,key) {const result={};rows.forEach(r=>{const k=key(r);result[k]=(result[k]||0n)+units(r.total_amount);});return Object.entries(result);}
function addOptions(el, values, field) {
  if (!el) throw new Error(`Missing ${field} in ${location.pathname}. Check the running project folder.`);
  const existing=new Set(Array.from(el.options, opt=>opt.value));
  values.forEach(v=>{if(!existing.has(v)){const opt=document.createElement('option');opt.value=opt.textContent=v;el.appendChild(opt);}});
}
function getFilter(id, labelText, initialValue, initialText, anchor) {
  let select=$(id);
  if(select instanceof HTMLSelectElement) return select;
  select=document.createElement('select'); select.id=id;
  select.add(new Option(initialText,initialValue));
  const label=document.createElement('label');label.textContent=labelText;label.appendChild(select);
  const parent=anchor?.closest('label');
  if(parent) parent.after(label);
  else (document.querySelector('main article')||document.querySelector('main')||document.body).prepend(label);
  return select;
}
function getCategorySelect(form, id) {
  if(!form) throw new Error(`Missing expense form in ${location.pathname}. Check the running project folder.`);
  const field=form.elements.namedItem('expense_category');
  if(field instanceof HTMLSelectElement) return field;
  const select=document.createElement('select'); select.name='expense_category';select.id=id;select.required=true;
  if(field instanceof HTMLElement) field.replaceWith(select);
  else {const label=document.createElement('label');label.textContent='Category';label.appendChild(select);form.prepend(label);}
  return select;
}
async function showStorageStatus(){
  let el=$('storage-status');
  if(!el){el=document.createElement('p');el.id='storage-status';(document.querySelector('main')||document.body).prepend(el);}
  try{
    const result=await api('/api/status');
    const version=document.body.dataset.version||'0.4.2';
    const mismatch=result.version!==version?` | Server version ${result.version}, expected ${version}.`:'';
    el.textContent=(result.backend==='local'?'Storage: Local SQLite (not connected to bucket)':`Storage: ${result.bucket} — ${result.connected?'Connected (list OK; write not tested)':result.message}`)+mismatch;
    el.classList.toggle('error',result.connected===false||!!mismatch);
  }catch(e){el.textContent=`Storage status unavailable: ${e.message}`;el.classList.add('error');}
}
async function dashboard() {
  const period=getFilter('period','Period','all','All time'), currencyFilter=getFilter('currency-filter','Currency','','No currency available',period);
  const rows=await api('/api/expenses');
  addOptions(period,[...new Set(rows.map(r=>r.date.slice(0,7)))].sort().reverse(),'period filter');
  const codes=[...new Set(rows.map(r=>r.currency).filter(Boolean))].sort();
  if(codes.length){currencyFilter.replaceChildren();addOptions(currencyFilter,codes,'currency filter');}
  function render(){
    const selected=period.value, currency=currencyFilter.value;
    const filtered=rows.filter(r=>r.currency===currency && (selected==='all'||r.date.startsWith(selected)));
    const sum=filtered.reduce((s,r)=>s+units(r.total_amount),0n);
    $('total').textContent=currency?money(amountFromUnits(sum),currency):'—';
    $('count').textContent=filtered.length;
    table($('recent'),filtered.slice(0,5));
    bars($('chart'),grouped(filtered,r=>r.expense_category).sort((a,b)=>a[1]===b[1]?0:a[1]>b[1]?-1:1),sum,currency);
    const trend=grouped(filtered,r=>selected==='all'?r.date.slice(0,7):r.date).sort((a,b)=>a[0].localeCompare(b[0]));
    bars($('trend'),trend,trend.reduce((m,r)=>r[1]>m?r[1]:m,0n),currency);
  }
  period.addEventListener('change',render);currencyFilter.addEventListener('change',render);render();
}
function formValues(form){const values=Object.fromEntries(new FormData(form));values.currency=values.currency.trim().toUpperCase();return values;}
function fillForm(form,record){for(const key of ['vendor_name','date','total_amount','currency','expense_category'])form.elements.namedItem(key).value=record[key]??'';}
async function transactions(){
  const form=$('edit-form'),dialog=$('edit-dialog');let rows=[],editing=null,busy=false;
  addOptions(getCategorySelect(form,'edit-category'),await api('/api/categories'),'edit category');
  const actions={edit(r){if(busy)return;editing=r.expense_id;fillForm(form,r);$('edit-error').textContent='';dialog.showModal();},async remove(r){if(busy||!confirm(`Delete expense for ${r.vendor_name}?`))return;busy=true;try{const result=await api(`/api/expenses/${r.expense_id}`,{method:'DELETE'});await refresh();status(result.receipt_cleanup_pending?'Expense deleted; receipt cleanup failed. Check server logs.':'Expense deleted.',result.receipt_cleanup_pending);}catch(e){status(e.message,true);}finally{busy=false;}}};
  function render(){const q=$('filter').value.toLowerCase();table($('records'),rows.filter(r=>`${r.vendor_name} ${r.expense_category} ${r.date} ${r.currency||""}`.toLowerCase().includes(q)),actions);}
  async function refresh(){rows=await api('/api/expenses');render();}
  $('filter').addEventListener('input',render);$('cancel-edit').addEventListener('click',()=>{if(!busy)dialog.close();});dialog.addEventListener('cancel',e=>{if(busy)e.preventDefault();});
  form.addEventListener('submit',async e=>{e.preventDefault();if(busy)return;busy=true;form.querySelector('button[type=submit]').disabled=true;try{await api(`/api/expenses/${editing}`,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(formValues(form))});dialog.close();await refresh();status('Expense updated.');}catch(e){$('edit-error').textContent=e.message;status(e.message,true);}finally{busy=false;form.querySelector('button[type=submit]').disabled=false;}});
  await refresh();
}
async function upload(){
  const form=$('expense');const category=getCategorySelect(form,'category');addOptions(category,await api('/api/categories'),'upload category');category.value='Others';let file=null,previewUrl=null,busy=false,savedId=null;
  function setBusy(value){busy=value;$('parse').disabled=value||!!savedId;$('save').disabled=value;for(const id of ['receipt','camera','auto-save'])$(id).disabled=value;}
  async function extract(){if(busy||savedId)return;if(!file){status('Choose an image first.',true);return;}setBusy(true);status('Correcting image and calling Cloud Vision / Natural Language…');try{const data=new FormData();data.append('file',file);data.append('auto_save',String($('auto-save').checked));const result=await api('/api/parse',{method:'POST',body:data});if(result.corrected_image){const corrected=result.corrected_image;const bytes=Uint8Array.from(atob(corrected.base64),c=>c.charCodeAt(0));file=new File([bytes],corrected.mime==='image/png'?'receipt.png':'receipt.jpg',{type:corrected.mime});if(previewUrl)URL.revokeObjectURL(previewUrl);previewUrl=URL.createObjectURL(file);$('preview').src=previewUrl;}const orientation=result.orientation||{};const notes=[];if(orientation.exif_corrected)notes.push('Camera orientation corrected');if(orientation.rotation_degrees)notes.push(`Auto-rotated ${orientation.rotation_degrees}° CCW`);const prep=result.preprocessing||{};if(prep.cropped)notes.push('Auto-cropped receipt');if(prep.denoised)notes.push('Light noise reduction');if(prep.reverted)notes.push('Crop / denoise reverted to protect OCR text');$('orientation-status').textContent=notes.join(' · ')||'No confident image correction needed.';fillForm(form,result.expense);if($('currency-hint'))$('currency-hint').textContent=result.expense.currency?`Detected currency: ${result.expense.currency}. Edit if incorrect.`:'Currency could not be determined. Type its ISO code before saving.';$('ocr').textContent=result.ocr_text;$('classification').textContent=JSON.stringify(result.classification,null,2);if(result.saved){savedId=result.saved.expense_id;$('save').textContent='Update saved expense';status('Automatically recorded. Review the fields or view the Transactions page.');}else{status('Review the extracted fields and save. Incomplete or unclassified receipts are not auto-saved.');}}catch(e){status(e.message,true);}finally{setBusy(false);}}
  function selectFile(selected){if(busy||!selected)return;if(!['image/jpeg','image/png'].includes(selected.type)||selected.size>8*1024*1024){status('Choose a JPEG or PNG under 8 MB.',true);return;}file=selected;savedId=null;$('save').textContent='Save expense';if(previewUrl)URL.revokeObjectURL(previewUrl);previewUrl=URL.createObjectURL(file);$('preview').src=previewUrl;$('preview').hidden=false;form.reset();category.value='Others';if($('currency-hint'))$('currency-hint').textContent='Currency is detected from the receipt. Enter its ISO code if not detected.';$('ocr').textContent='';$('classification').textContent='';$('orientation-status').textContent='';setBusy(false);status('Receipt selected. Extracting…');extract();}
  $('receipt').addEventListener('change',e=>{selectFile(e.target.files[0]);e.target.value='';});$('camera').addEventListener('change',e=>{selectFile(e.target.files[0]);e.target.value='';});const drop=$('drop');drop.addEventListener('dragover',e=>{e.preventDefault();drop.classList.add('drag');});drop.addEventListener('dragleave',()=>drop.classList.remove('drag'));drop.addEventListener('drop',e=>{e.preventDefault();drop.classList.remove('drag');selectFile(e.dataTransfer.files[0]);});$('parse').addEventListener('click',extract);
  form.addEventListener('submit',async e=>{e.preventDefault();if(busy)return;setBusy(true);try{const values=formValues(form);if(savedId){await api(`/api/expenses/${savedId}`,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(values)});}else{const data=new FormData();data.append('payload',JSON.stringify(values));if(file)data.append('file',file);await api('/api/expenses',{method:'POST',body:data});}location.href='/transactions';}catch(e){status(e.message,true);}finally{setBusy(false);}});
}
showStorageStatus();
const page=document.body.dataset.page || ({'/':'index','/upload':'upload','/transactions':'transactions'}[location.pathname]);document.querySelectorAll('nav a').forEach(a=>a.classList.toggle('active',a.pathname===location.pathname));({index:dashboard,upload,transactions}[page])().catch(e=>status(e.message,true));
