import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { apiFetch } from './api'
import { notify } from './ui'
import { RefreshCw } from 'lucide-react'
import './Strategy.css'

type Memory = {
 id:string; kind:string; title:string; channel:string; source_label:string; audience:string;
 approach:string; lesson:string; evidence_notes:string; confidence:string; state:string;
 created_at:string; updated_at:string
}
type Analytics = {
 methodology:string
 summary:{total_prospects:number;prospects_with_outcome:number;prospects_without_outcome:number;outcome_coverage_rate:number|null;won:number;lost:number;no_response:number;not_fit:number;won_value_by_currency:Record<string,string>}
 by_source:{source:string;lead_count:number;resolved_count:number;won:number;lost:number;no_response:number;not_fit:number}[]
 by_channel:{channel:string;prospects_contacted:number;won:number;lost:number;no_response:number;not_fit:number}[]
}
type OwnerProfile = {
 exists:boolean; confirmed:boolean; brand_name:string; services:string[]; technical_stack:string[];
 preferred_work:string[]; target_markets:string[]; positioning:string; outreach_language:string;
 translation_language:string; communication_style:string; do_not_claim:string[]
}
const profileDefaults:OwnerProfile = {
 exists:false,confirmed:false,brand_name:'VORNEX',
 services:['Company and personal websites','Full-stack web applications (Django + React)','E-commerce websites and online stores','Custom admin panels and business dashboards','Debugging and bug fixing','Website maintenance and technical support','Performance optimization','Responsive and mobile UI improvements','UI/UX refinement and frontend implementation','REST API development and third-party integrations','Technical SEO improvements','Deployment and production configuration'],
 technical_stack:['HTML','CSS','JavaScript','Python','Django','Django REST Framework','React','TypeScript','PostgreSQL','REST APIs','Playwright','Git'],
 preferred_work:['Complete company website builds','E-commerce projects','Custom dashboards and internal tools','Website debugging and maintenance'],target_markets:['International clients'],
 positioning:'',outreach_language:'en',translation_language:'fa',
 communication_style:'Professional, concise, specific, evidence-based',
 do_not_claim:['Do not claim unverified results or capabilities','Do not send outreach without owner approval']
}
const splitLines=(value:string)=>value.split(String.fromCharCode(10)).map(x=>x.trim()).filter(Boolean)
const empty={kind:'lead_source',title:'',channel:'',source_label:'',audience:'',approach:'',lesson:'',evidence_notes:'',confidence:'0.5',state:'active'}
const kinds=[['lead_source','منبع جذب لید'],['outreach','روش ارتباط‌گیری'],['qualification','معیار صلاحیت‌سنجی'],['positioning','جایگاه‌سازی']]
const apiError=async(r:Response)=>{try{const d=await r.json();return typeof d.error==='string'?d.error:'درخواست ناموفق بود.'}catch{return 'خطا در ارتباط با سرور.'}}
export default function Strategy(){
 const [items,setItems]=useState<Memory[]>([])
 const [analytics,setAnalytics]=useState<Analytics|null>(null)
 const [profile,setProfile]=useState<OwnerProfile>(profileDefaults)
 const [profileBusy,setProfileBusy]=useState(false)
 const [form,setForm]=useState(empty)
 const [editing,setEditing]=useState<string|null>(null)
 const [busy,setBusy]=useState(false)
 const [error,setError]=useState('')
 const load=useCallback(async()=>{
  try{
   const [m,a,p]=await Promise.all([apiFetch('/api/strategy-memory/'),apiFetch('/api/analytics/outcomes/'),apiFetch('/api/owner-profile/')])
   if(!m.ok)throw Error(await apiError(m))
   if(!a.ok)throw Error(await apiError(a))
   if(!p.ok)throw Error(await apiError(p))
   const md=await m.json(),ad=await a.json(),pd=await p.json()
   setItems(md.items||[]);setAnalytics(ad);setProfile(pd)
  }catch(e){setError(e instanceof Error?e.message:'بارگذاری اطلاعات ناموفق بود.')}
 },[])
 useEffect(()=>{const timer=window.setTimeout(()=>void load(),0);return()=>window.clearTimeout(timer)},[load])
 const save=async(e:FormEvent)=>{
  e.preventDefault();if(!form.title.trim())return
  setBusy(true);setError('')
  try{
   const url=editing?'/api/strategy-memory/'+editing+'/':'/api/strategy-memory/'
   const r=await apiFetch(url,{method:editing?'PATCH':'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(form)})
   if(!r.ok)throw Error(await apiError(r))
   setForm(empty);setEditing(null);await load();notify(editing?'یادداشت راهبردی به‌روزرسانی شد.':'یادداشت راهبردی ثبت شد.')
  }catch(e){setError(e instanceof Error?e.message:'ذخیره انجام نشد.')}
  finally{setBusy(false)}
 }
 const edit=(item:Memory)=>{
  setEditing(item.id)
  setForm({kind:item.kind,title:item.title,channel:item.channel,source_label:item.source_label,audience:item.audience,approach:item.approach,lesson:item.lesson,evidence_notes:item.evidence_notes,confidence:item.confidence,state:item.state})
  window.scrollTo({top:0,behavior:'smooth'})
 }
 const remove=async(id:string)=>{
  if(!window.confirm('این یادداشت راهبردی حذف شود؟'))return
  setBusy(true);setError('')
  try{const r=await apiFetch('/api/strategy-memory/'+id+'/',{method:'DELETE'});if(!r.ok)throw Error(await apiError(r));await load();notify('یادداشت راهبردی حذف شد.')}
  catch(e){setError(e instanceof Error?e.message:'حذف انجام نشد.')}
  finally{setBusy(false)}
 }
 const saveProfile=async(e:FormEvent)=>{
  e.preventDefault();setProfileBusy(true);setError('')
  try{
   const r=await apiFetch('/api/owner-profile/',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({...profile,confirm_profile:true})})
   if(!r.ok)throw Error(await apiError(r))
   setProfile(await r.json());notify('پروفایل VORNEX ذخیره و تأیید شد.')
  }catch(e){setError(e instanceof Error?e.message:'ذخیره پروفایل انجام نشد.')}
  finally{setProfileBusy(false)}
 }
 const s=analytics?.summary
 return <div className="strategy-workspace" dir="rtl">
  <header className="strategy-heading"><div><div className="strategy-kicker">VORNEX / LEARNING LOOP</div><h1>حافظه راهبردی و تحلیل نتایج</h1><p>یادگیری از داده‌های ثبت‌شده در مسیر جذب مشتری؛ بدون حدس‌زدن علت موفقیت یا شکست.</p></div><button className="strategy-refresh" onClick={()=>{setError('');void load()}} disabled={busy}><RefreshCw size={15}/> به‌روزرسانی داده‌ها</button></header>
  {error&&<div className="strategy-error" role="alert">{error}</div>}
   <section className="strategy-section owner-profile-section">
    <div className="strategy-section-title"><div><h2>پروفایل کاری VORNEX</h2><p>منبع مرجع خدمات، مهارت‌ها و قواعد ارتباطی. تا وقتی تأییدش نکنی، نباید مبنای تولید پیام یا پیشنهاد قرار بگیرد.</p></div><span className={profile.confirmed?'owner-profile-status confirmed':'owner-profile-status'}>{profile.confirmed?'تأییدشده':'پیش‌نویس؛ نیازمند تأیید'}</span></div>
    <details className="strategy-advanced-editor owner-profile-editor">
     <summary>ویرایش خدمات، مهارت‌ها و بازار هدف VORNEX</summary>
     <p className="strategy-editor-hint">این اطلاعات فقط پس از ذخیره و تأیید تو در تحلیل فرصت‌ها استفاده می‌شود. اگر مطمئن نیستی، فعلاً دست نزن.</p>
     <form className="strategy-form" onSubmit={saveProfile}>
     <label><span>نام برند</span><input maxLength={100} value={profile.brand_name} onChange={e=>setProfile({...profile,brand_name:e.target.value,confirmed:false})}/></label>
     <label><span>زبان پیام خروجی</span><select value={profile.outreach_language} onChange={e=>setProfile({...profile,outreach_language:e.target.value,confirmed:false})}><option value="en">English</option><option value="fa">فارسی</option></select></label>
     <label><span>زبان ترجمه برای مالک</span><select value={profile.translation_language} onChange={e=>setProfile({...profile,translation_language:e.target.value,confirmed:false})}><option value="fa">فارسی</option><option value="en">English</option><option value="none">بدون ترجمه</option></select></label>
     <label><span>سبک ارتباطی</span><input maxLength={120} value={profile.communication_style} onChange={e=>setProfile({...profile,communication_style:e.target.value,confirmed:false})}/></label>
     <label className="strategy-full"><span>خدمات قابل ارائه؛ هر مورد در یک خط</span><textarea rows={12} value={profile.services.join(String.fromCharCode(10))} onChange={e=>setProfile({...profile,services:splitLines(e.target.value),confirmed:false})}/></label>
     <label className="strategy-full"><span>فناوری‌ها و ابزارهای واقعی؛ هر مورد در یک خط</span><textarea rows={10} value={profile.technical_stack.join(String.fromCharCode(10))} onChange={e=>setProfile({...profile,technical_stack:splitLines(e.target.value),confirmed:false})}/></label>
     <label className="strategy-full"><span>نوع پروژه‌های اولویت‌دار؛ هر مورد در یک خط</span><textarea rows={2} value={profile.preferred_work.join(String.fromCharCode(10))} onChange={e=>setProfile({...profile,preferred_work:splitLines(e.target.value),confirmed:false})}/></label>
     <label className="strategy-full"><span>بازارهای هدف؛ هر مورد در یک خط</span><textarea rows={2} value={profile.target_markets.join(String.fromCharCode(10))} onChange={e=>setProfile({...profile,target_markets:splitLines(e.target.value),confirmed:false})}/></label>
     <label className="strategy-full"><span>جایگاه‌سازی و توضیح ارزش پیشنهادی</span><textarea rows={3} value={profile.positioning} onChange={e=>setProfile({...profile,positioning:e.target.value,confirmed:false})}/></label>
     <label className="strategy-full"><span>ادعاها و اقدام‌های ممنوع؛ هر مورد در یک خط</span><textarea rows={2} value={profile.do_not_claim.join(String.fromCharCode(10))} onChange={e=>setProfile({...profile,do_not_claim:splitLines(e.target.value),confirmed:false})}/></label>
     <div className="strategy-form-actions"><button className="strategy-save" disabled={profileBusy||!profile.brand_name.trim()}>{profileBusy?'ذخیره...':'تأیید و ذخیره پروفایل'}</button></div>
    </form>
    </details>
   </section>
  <section className="strategy-section">
   <div className="strategy-section-title"><div><h2>تحلیل عملکرد قیف</h2><p>مبنای محاسبه: آخرین نتیجه ثبت‌شده برای هر مشتری بالقوه.</p></div></div>
   {s?<><div className="strategy-metrics">
    <article><span>کل مشتریان بالقوه</span><b>{s.total_prospects}</b></article>
    <article><span>دارای نتیجه ثبت‌شده</span><b>{s.prospects_with_outcome}</b></article>
    <article><span>بدون نتیجه</span><b>{s.prospects_without_outcome}</b></article>
    <article><span>پوشش ثبت نتیجه</span><b>{s.outcome_coverage_rate===null?'—':Math.round(s.outcome_coverage_rate*100)+'٪'}</b></article>
    <article><span>برنده‌شده</span><b>{s.won}</b></article>
    <article><span>از دست‌رفته</span><b>{s.lost}</b></article>
    <article><span>بدون پاسخ</span><b>{s.no_response}</b></article>
    <article><span>عدم تناسب</span><b>{s.not_fit}</b></article>
   </div>
   {Object.keys(s.won_value_by_currency).length>0&&<div className="strategy-revenue"><b>ارزش قراردادهای ثبت‌شده به‌عنوان موفق:</b> {Object.entries(s.won_value_by_currency).map(([currency,value])=>currency+' '+value).join(' · ')}</div>}
   <div className="strategy-breakdowns">
    <div className="strategy-panel"><h3>نتایج بر اساس منبع ثبت‌شده</h3>{analytics?.by_source.length?analytics.by_source.map(row=><div className="strategy-row" key={row.source}><b>{row.source}</b><span>{row.lead_count} لید</span><span>{row.won} موفق</span><span>{row.lost} ناموفق</span><small>{row.resolved_count} نتیجه ثبت‌شده</small></div>):<p className="strategy-empty">هنوز داده‌ای برای مقایسه منابع وجود ندارد.</p>}</div>
    <div className="strategy-panel"><h3>نتایج بر اساس کانال ارتباطی</h3>{analytics?.by_channel.length?analytics.by_channel.map(row=><div className="strategy-row" key={row.channel}><b>{row.channel}</b><span>{row.prospects_contacted} مشتری</span><span>{row.won} موفق</span><span>{row.lost} ناموفق</span></div>):<p className="strategy-empty">هنوز تعاملی ثبت نشده است.</p>}</div>
   </div>
   <p className="strategy-methodology">{analytics?.methodology}</p>
   </>:<p className="strategy-empty">در حال بارگذاری تحلیل‌ها...</p>}
  </section>
  <section className="strategy-section">
   <div className="strategy-section-title"><div><h2>{editing?'ویرایش یادداشت راهبردی':'ثبت تجربه (اختیاری)'}</h2><p>این فرم برای ثبت تجربه واقعی جذب مشتری است و استفاده از آن اجباری نیست. فقط وقتی نتیجه یا درس قابل اتکایی داری چیزی ثبت کن؛ در غیر این صورت خالی بماند.</p></div></div>
   <details className="strategy-advanced-editor memory-editor">
     <summary>{editing?'ویرایش یادداشت راهبردی':'ثبت یک یادگیری واقعی (اختیاری)'}</summary>
     <p className="strategy-editor-hint">فقط وقتی یک نتیجه واقعی از جذب مشتری، منبع سرنخ یا پیام‌ها به دست آمد، اینجا ثبتش کن. برای استفاده روزمره لازم نیست وارد این بخش شوی.</p>
     <form className="strategy-form" onSubmit={save}>
    <label><span>نوع یادداشت</span><select value={form.kind} onChange={e=>setForm({...form,kind:e.target.value})}>{kinds.map(([v,l])=><option key={v} value={v}>{l}</option>)}</select></label>
    <label><span>عنوان *</span><input required maxLength={180} value={form.title} onChange={e=>setForm({...form,title:e.target.value})} placeholder="مثلاً پیام اولیه مبتنی بر یک یافته واقعی"/></label>
    <label><span>کانال</span><input maxLength={40} value={form.channel} onChange={e=>setForm({...form,channel:e.target.value})} placeholder="LinkedIn / Email"/></label>
    <label><span>منبع لید</span><input maxLength={160} value={form.source_label} onChange={e=>setForm({...form,source_label:e.target.value})} placeholder="معرفی، دایرکتوری، جست‌وجوی دستی..."/></label>
    <label><span>مخاطب هدف</span><input maxLength={160} value={form.audience} onChange={e=>setForm({...form,audience:e.target.value})}/></label>
    <label><span>میزان اطمینان: {Math.round(Number(form.confidence)*100)}٪</span><input type="range" min="0" max="1" step="0.05" value={form.confidence} onChange={e=>setForm({...form,confidence:e.target.value})}/></label>
    <label className="strategy-full"><span>روش یا فرضیه</span><textarea rows={3} value={form.approach} onChange={e=>setForm({...form,approach:e.target.value})}/></label>
    <label className="strategy-full"><span>درس یا نتیجه‌ای که ثبت می‌کنی</span><textarea rows={3} value={form.lesson} onChange={e=>setForm({...form,lesson:e.target.value})}/></label>
    <label className="strategy-full"><span>شواهد و نمونه‌ها</span><textarea rows={2} value={form.evidence_notes} onChange={e=>setForm({...form,evidence_notes:e.target.value})}/></label>
    <label><span>وضعیت</span><select value={form.state} onChange={e=>setForm({...form,state:e.target.value})}><option value="active">فعال</option><option value="retired">بایگانی‌شده</option></select></label>
    <div className="strategy-form-actions"><button className="strategy-save" disabled={busy||!form.title.trim()}>{editing?'ذخیره تغییرات':'ثبت در حافظه'}</button>{editing&&<button type="button" className="strategy-cancel" onClick={()=>{setEditing(null);setForm(empty)}}>لغو ویرایش</button>}</div>
   </form>
    </details>
   <div className="strategy-memory-list">{items.map(item=><article className="strategy-memory-card" key={item.id}>
    <div className="strategy-memory-top"><div><span className="strategy-kind">{kinds.find(([v])=>v===item.kind)?.[1]||item.kind}</span><h3>{item.title}</h3></div><span className={item.state==='active'?'strategy-active':'strategy-retired'}>{item.state==='active'?'فعال':'بایگانی'}</span></div>
    <div className="strategy-tags">{item.channel&&<span>{item.channel}</span>}{item.source_label&&<span>{item.source_label}</span>}{item.audience&&<span>{item.audience}</span>}<span>اطمینان {Math.round(Number(item.confidence)*100)}٪</span></div>
    {item.approach&&<p><b>روش:</b> {item.approach}</p>}{item.lesson&&<p><b>یادگیری:</b> {item.lesson}</p>}{item.evidence_notes&&<p><b>شواهد:</b> {item.evidence_notes}</p>}
    <div className="strategy-card-actions"><button onClick={()=>edit(item)}>ویرایش</button><button onClick={()=>void remove(item.id)} disabled={busy}>حذف</button></div>
   </article>)}{!items.length&&<p className="strategy-empty">هنوز یادداشت راهبردی ثبت نشده است.</p>}</div>
  </section>
 </div>
}
