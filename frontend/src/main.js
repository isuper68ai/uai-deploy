import {update,changes,importState} from './store.js';
import {roles,statuses,uid,money,normalize,contactKey,fail,orderDetails,bookingDetails,transitions,addHistory,restaurantNow} from './domain.js';
import {escape as e,button,field,form,options,auth,home,editor,recordForm,settings,label,addHours} from './views.js';
import {requestReply} from './chat.js';

const root = document.querySelector('#app');
let state;
let userId = sessionStorage.getItem('user');
let dialogId = sessionStorage.getItem('dialog');
let guest = sessionStorage.getItem('guest') ?? uid();
sessionStorage.setItem('guest',guest);
let notice = '';
const menuFilter = {category:'',query:''};
const user = data => data.users.find(item=>item.id===userId&&!item.blocked&&!item.deleted);
const staff = account => ['admin','manager'].includes(account?.role);
const customer = account => account?.role !== 'kitchen';
const own = (dialog,account) => dialog && (account ? dialog.userId===account.id : dialog.guest===guest);
const get = (data,section,id) => data[section].find(item=>item.id===id);
const titles = {orders:'Заказы',bookings:'Бронирования',questions:'Вопросы клиентов',dialogs:'Диалоги',dishes:'Меню',services:'Услуги',settings:'Настройки',users:'Администрирование'};
const formats = new TextEncoder();

async function digest(password,salt) {
  const key = await crypto.subtle.importKey('raw',formats.encode(password),'PBKDF2',false,['deriveBits']);
  const bytes = await crypto.subtle.deriveBits({name:'PBKDF2',salt:formats.encode(salt),iterations:100000,hash:'SHA-256'},key,256);
  return Array.from(new Uint8Array(bytes),byte=>byte.toString(16).padStart(2,'0')).join('');
}
function selectDialog(id) {
  dialogId=id;
  if (id) sessionStorage.setItem('dialog',id);
  else sessionStorage.removeItem('dialog');
}
function logIn(id) {
  userId=id;
  if (id) sessionStorage.setItem('user',id);
  else sessionStorage.removeItem('user');
}
function createDialog(data,account) {
  const dialog={id:uid(),title:'Новый диалог',userId:account?.id,guest:account?undefined:guest,messages:[],createdAt:new Date().toISOString()};
  data.dialogs.push(dialog);
  return dialog;
}
function current(data,create=false) {
  const account=user(data);
  const selected=get(data,'dialogs',dialogId);
  if (own(selected,account)) return selected;
  if (!create) return data.dialogs.findLast(item=>own(item,account));
  const recent=data.dialogs.findLast(item=>own(item,account));
  if (recent) return recent;
  return createDialog(data,account);
}
function say(dialog,role,author,text,draft) {
  dialog.messages.push({role,author,text,draft,time:new Date().toISOString()});
  if (role==='user' && dialog.title==='Новый диалог') dialog.title=text.slice(0,55);
}
function notify(data,item,message) {
  const dialog=get(data,'dialogs',item.dialogId);
  if (dialog) say(dialog,'system',data.settings.assistant,message);
}
function resume(data,id) {
  for (const dialog of data.dialogs.filter(item=>own(item,null))) {
    dialog.userId=id;
    delete dialog.guest;
  }
}
function requireStaff(data) {
  const account=user(data);
  if (!staff(account)) fail('Раздел доступен сотрудникам.');
  return account;
}
function allowed(record,account,section) {
  return account && (staff(account) || record.userId===account.id ||
    (account.role==='kitchen'&&section==='orders'));
}
function go(path) {
  if (location.pathname!==path) history.pushState(null,'',path);
  render();
  window.scrollTo(0,0);
}
function tab(path,section) {
  return `<a href="${path}" ${location.pathname===path?'class="active" aria-current="page"':''}>${titles[section]}</a>`;
}
function draftView(id) {
  const draft=get(state,'drafts',id);
  if (!draft) return '';
  const {kind,payload,details,result}=draft;
  const title={order:'Ваш заказ',booking:'Ваше бронирование',question:'Вопрос менеджеру'}[kind];
  let summary;
  if (kind==='order') {
    summary=`<ul>${details.items.map(item=>`<li>${e(item.name)} × ${item.quantity} — ${money(item.price*item.quantity)}</li>`).join('')}</ul>
    <p>Получение: ${payload.fulfillment==='hall'?'В зале, стол № '+e(payload.table):'Навынос'}</p><p>К ${e(payload.time.replace('T',' '))}</p><p><strong>Итого: ${money(details.total)}</strong></p>`;
  } else if (kind==='booking') {
    summary=`<p class="booking-table-caption">${payload.whole?'Весь ресторан':payload.table?'Выбран стол № '+e(payload.table):'Выберите столик на плане'}</p>
    <p>Гостей: ${e(payload.guests)}</p><p>${e(payload.start.replace('T',' '))} — ${e(payload.end.replace('T',' '))}</p>`;
    if (!payload.whole&&!result) {
      const available=new Set(availableTables(state,payload));
      const rows=Array.from({length:Math.ceil(state.tables.length/5)},(_,row)=>`<div class="inline-table-row">${state.tables.slice(row*5,row*5+5).map(table=>{
        const selected=payload.table===table.id;
        const free=available.has(table.id);
        return `<button type="button" class="inline-table ${selected?'selected':''}" data-action="draft-table" data-id="${e(id)}" data-table="${e(table.id)}" aria-pressed="${selected}" aria-label="Стол № ${e(table.id)}, ${table.capacity} места" ${free?'':'disabled'}><strong>№ ${e(table.id)}</strong><span>${table.capacity} места</span><small>${selected&&free?'Выбран':free?'Свободен':'Недоступен'}</small></button>`;
      }).join('')}</div>`).join('');
      summary+=`<div class="inline-floor-plan" role="group" aria-label="План зала"><div class="window-line">ПАНОРАМНЫЕ ОКНА</div>${rows}</div>`;
    }
  } else summary=`<p>${e(payload.text)}</p>`;
  const action=result?`<p class="draft-confirmed">Подтверждено · № ${e(result.slice(0,8))}</p>`:!user(state)?
    '<p class="quiet">Для оформления войдите или зарегистрируйтесь. Диалог сохранится.</p><a class="btn-primary" href="/login">Войти и продолжить</a>':
    `<button type="button" class="btn-primary" data-action="confirm" data-id="${e(id)}" ${kind==='booking'&&!payload.whole&&!payload.table?'disabled':''}>${{order:'Подтвердить заказ',booking:'Подтвердить бронирование',question:'Передать менеджеру'}[kind]}</button>`;
  return `<div class="draft-card"><h3>${title}</h3>${summary}${payload.comment?`<p>Пожелания: ${e(payload.comment)}</p>`:''}${action}</div>`;
}
function catalog(section) {
  return `<div class="panel section-card"><details><summary>Добавить</summary>${editor(section)}</details></div>
  ${field('Поиск','search').replace('name="search"','data-filter="catalog"')}
  ${state[section].filter(item=>!item.deleted).map(item=>`<details class="panel section-card" data-search="${e([item.name,item.ingredients,item.login,item.email,item.phone].join(' '))}"><summary>${e(item.name)} ${item.role?'· '+roles[item.role]:''}</summary>
  ${editor(section,item)} ${button('Удалить','delete',item.id,`data-section="${section}"`)}</details>`).join('')}`;
}
function overview(section,account) {
  const rows=state[section].filter(item=>allowed(item,account,section));
  const filters=Object.entries(statuses[section]).map(([id,title])=>`<option value="${id}">${e(title)}</option>`).join('');
  return `<div class="filter-bar"><label class="field">Статус<select data-filter="status"><option value="">Все</option>${filters}</select></label>
  <label class="field">Поиск<input data-filter="records" type="search"></label>
  ${section!=='questions'?'<label class="field">Дата<input data-filter="date" type="date"></label>':''}
  ${section==='orders'?'<label class="field">Оплата<select data-filter="paid"><option value="">Все</option><option value="true">Оплачен</option><option value="false">Не оплачен</option></select></label><label class="field">Получение<select data-filter="fulfillment"><option value="">Все</option><option value="hall">В зале</option><option value="takeaway">Навынос</option></select></label><label class="field">Канал<select data-filter="channel"><option value="">Все</option><option value="online">Онлайн</option><option value="offline">Вручную</option></select></label>':''}
  ${staff(account)&&section!=='questions'?button('Добавить вручную',section==='orders'?'order':'booking','','data-manual="1"'):''}</div>
  <div class="record-grid">${rows.map(item=>detail(section,item,account)).join('') || '<p>Записей пока нет.</p>'}</div>`;
}
function detail(section,item,account) {
  const history=state.history.filter(entry=>entry.itemId===item.id);
  let body;
  if (section==='orders') {
    body=`<p>${e(item.customer)} · ${e(item.contact)} · ${e(item.time.replace('T',' '))}</p><p>${item.fulfillment==='hall'?'В зале · стол № '+e(item.table):'Навынос'} · ${item.channel==='offline'?'Вручную':'Онлайн'}</p><ul>${item.items.map(dish=>`<li>${e(dish.name)} × ${dish.quantity} · ${money(dish.price)}</li>`).join('')}</ul><p>${money(item.total)} · ${item.paid?'Оплачен':'Не оплачен'}</p>
    ${staff(account)?button(item.paid?'Снять отметку оплаты':'Отметить оплату','pay',item.id):''}`;
  } else if (section==='bookings') {
    body=`<p>${e(item.customer)} · ${e(item.contact)} · ${item.guests} гостей</p><p>${e(item.start.replace('T',' '))} — ${e(item.end.replace('T',' '))} · ${item.whole?'Весь ресторан':'Стол № '+e(item.table)}</p>`;
  } else {
    const dialog=get(state,'dialogs',item.dialogId);
    body=`<p>${e(item.text)}</p><p>Клиент: ${e(get(state,'users',item.userId)?.name)} · Ответственный: ${e(get(state,'users',item.manager)?.name??'не назначен')}</p>
    ${(dialog?.messages??[]).map(message=>`<p class="message-text"><strong>${e(message.author)}</strong> · ${e(message.text)}</p>`).join('')}
    ${staff(account)?form('reply',field('Ответ','reply','','text','required maxlength="6000"'),'Ответить',item.id)+form('assign',
      `<label class="field">Ответственный<select name="manager">${options({'':'Не назначен',...Object.fromEntries(state.users.filter(candidate=>staff(candidate)&&!candidate.blocked&&!candidate.deleted).map(candidate=>[candidate.id,candidate.name]))},item.manager)}</select></label>`,'Назначить',item.id):button('Открыть диалог','open-dialog',item.dialogId)}`;
  }
  return `<article class="panel record-card" data-status="${e(item.status)}" data-date="${e((item.time??item.start??'').slice(0,10))}" data-paid="${e(item.paid)}" data-fulfillment="${e(item.fulfillment)}" data-channel="${e(item.channel)}" data-search="${e([item.customer,item.contact,item.text,item.time,item.start].join(' '))}"><h2><a href="/${section}/${encodeURIComponent(item.id)}">${titles[section]} · ${e(item.id.slice(0,8))}</a></h2><p class="status status-${e(item.status)}">${e(label(section,item.status))}</p>${body}
  ${item.comment?`<p>${e(item.comment)}</p>`:''}
  ${staff(account)&&((section==='orders'&&['new','accepted'].includes(item.status))||(section==='bookings'&&item.status==='confirmed'))?button('Редактировать',section==='orders'?'order':'booking',item.id,'data-manual="1"'):''}
  <div class="button-row">${transitions(section,item,account.role).map(status=>button(label(section,status),'status',item.id,`data-section="${section}" data-status="${status}"`)).join('')}</div>
  ${history.length?`<details><summary>История</summary><ul>${history.map(entry=>`<li>${e(entry.description)} · ${e(new Date(entry.time).toLocaleString('ru'))}</li>`).join('')}</ul></details>`:''}</article>`;
}
function clientRecords(section,account) {
  let cards=[];
  if (section==='dialogs') {
    cards=state.dialogs.filter(dialog=>own(dialog,account)&&dialog.messages.length).toReversed().map(dialog=>{
      const date=dialog.createdAt??dialog.messages[0]?.time;
      return `<article class="panel record-card"><h2>${e(dialog.title)}</h2>
      ${date?`<p class="quiet">${e(new Date(date).toLocaleString('ru'))}</p>`:''}
      ${button('Продолжить диалог','open-dialog',dialog.id)}</article>`;
    });
  } else if (statuses[section]) {
    cards=state[section].filter(item=>item.userId===account.id).toReversed().map(item=>{
      const number=e(item.id.slice(0,8));
      const badge=`<span class="status status-${e(item.status)}">${e(label(section,item.status))}</span>`;
      const path='/'+section+'/'+encodeURIComponent(item.id);
      if (section==='orders') return `<article class="panel record-card"><div class="record-heading"><h2>Заказ № ${number}</h2>${badge}</div>
      <p>${item.fulfillment==='hall'?'В зале · стол № '+e(item.table):'Навынос'} · ${item.channel==='offline'?'Вручную':'Онлайн'}</p><p>К ${e(item.time.replace('T',' '))}</p>
      <p class="record-total">${money(item.total)} <small>${item.paid?'Оплачен':'Не оплачен'}</small></p><a class="btn-secondary" href="${path}">Открыть заказ</a>
      ${item.status==='new'?`<button type="button" class="danger-link" data-action="status" data-section="orders" data-status="cancelled" data-id="${e(item.id)}">Отменить</button>`:''}</article>`;
      if (section==='bookings') return `<article class="panel record-card"><div class="record-heading"><h2>Бронь № ${number}</h2>${badge}</div>
      <p>${item.whole?'Весь ресторан':'Стол № '+e(item.table)} · ${item.guests} гостей</p><p>${e(item.start.replace('T',' '))} — ${e(item.end.replace('T',' '))}</p>
      ${item.comment?`<p class="quiet">${e(item.comment)}</p>`:''}
      ${item.status==='confirmed'&&item.start>restaurantNow(state.settings.timezone)?`<button type="button" class="danger-link ms-0" data-action="status" data-section="bookings" data-status="cancelled" data-id="${e(item.id)}">Отменить бронирование</button>`:''}</article>`;
      return `<article class="panel record-card"><div class="record-heading"><span class="eyebrow">ВОПРОС № ${number}</span>${badge}</div>
      <h2><a href="${path}">${e(item.text)}</a></h2><a class="btn-secondary" href="${path}">Посмотреть ответ</a></article>`;
    });
  }
  return `<div class="record-grid">${cards.join('')||'<section class="panel empty-state"><h2>Здесь пока тихо</h2><p>Начните диалог с AI-администратором — поможем с вашими планами.</p><a class="btn-secondary" href="/">Начать диалог</a></section>'}</div>`;
}
function render() {
  const account=user(state);
  const [,route,section]=location.pathname.split('/');
  const mine=route==='my';
  let content;
  if (!route) content=home(state,current(state),draftView,customer(account),Boolean(account&&customer(account)),menuFilter);
  else if (route==='login'||route==='register') content=auth(route==='register',state.settings.title);
  else if (route==='admin'&&account?.role==='admin') content=`<section class="shell page-space"><h1>Администрирование</h1><div class="button-row">${button('Проверить настройки AI','check-ai')} ${button('Экспорт JSON','export')} ${button('Импорт JSON','import')}</div>${catalog('users')}</section>`;
  else if (mine&&account&&customer(account)) content=`<section class="shell page-space"><div class="page-heading"><div><span class="eyebrow">ЛИЧНОЕ ПРОСТРАНСТВО</span><h1>Мои обращения</h1><p class="quiet">Ваши планы, заказы и разговоры — в одном месте.</p></div><a class="btn-primary" href="/">К AI-администратору</a></div>
  <nav class="section-tabs" aria-label="Личный кабинет">${['dialogs','orders','bookings','questions'].map(key=>tab('/my/'+key,key)).join('')}</nav>${clientRecords(section,account)}</section>`;
  else if (route==='settings'&&(staff(account)||(account?.role==='kitchen'&&section==='orders'))) {
    const tabs=staff(account)?['settings','services','dishes','orders','bookings','questions']:['orders'];
    content=`<section class="shell page-space"><h1>${e(titles[section]??'Рабочий раздел')}</h1><nav class="section-tabs">${tabs.map(key=>tab('/settings/'+key,key)).join('')}</nav>
    ${section==='settings'?settings(state.settings):['services','dishes'].includes(section)?catalog(section):statuses[section]?overview(section,account):''}</section>`;
  } else if (statuses[route]&&section) {
    const item=get(state,route,decodeURIComponent(section));
    if (item&&allowed(item,account,route)) content=`<section class="shell page-space"><a class="back-link" href="/${account.role==='client'?'my':'settings'}/${route}">← ${titles[route]}</a>${detail(route,item,account)}</section>`;
  }
  root.innerHTML=`<a class="skip-link" href="#main">Перейти к содержимому</a><header class="site-header"><div class="shell header-inner">
  <a class="brand" href="/" aria-label="${e(state.settings.title)} — главная"><span class="brand-mark" aria-hidden="true"><svg viewBox="0 0 32 32" fill="none"><path d="M10 5v8m-4-8v8c0 3 8 3 8 0V5M10 16v11M24 5c-5 4-7 12 0 12V5zm0 12v10" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg></span>
  <span>${e(state.settings.title)}<small>РЕСТОРАН &amp; AI-АДМИНИСТРАТОР</small></span></a>
  <button class="mobile-menu" data-action="menu" aria-expanded="false" aria-controls="main-nav">Меню <span aria-hidden="true">☰</span></button>
  <nav class="main-nav" id="main-nav" aria-label="Главное меню">${customer(account)?`<a ${!route?'class="current" aria-current="page"':''} href="/">Мы предлагаем</a>`:''}
  ${account?`${customer(account)?`<a ${mine?'class="current"':''} href="/my/dialogs">Мои обращения</a>`:''}${staff(account)?'<a href="/settings/settings">Настройки</a><a href="/settings/orders">Обработка заказов</a>':account.role==='kitchen'?'<a href="/settings/orders">Заказы</a>':''}
    ${account.role==='admin'?'<a href="/admin">Администрирование</a>':''}<div class="user-menu"><span>${e(account.name)}<small>${roles[account.role]}</small></span><button class="nav-logout" data-action="logout">Выйти</button></div>`:'<a href="/login">Войти</a><a class="nav-register" href="/register">Зарегистрироваться</a>'}</nav></div></header>
  <main id="main">${content??'<section class="shell page-space"><h1>Раздел недоступен</h1><a href="/">На главную</a></section>'}</main>
  <footer class="site-footer"><div class="shell footer-inner"><span class="footer-brand">${e(state.settings.title)}</span><span>${e(state.settings.address)}</span><span>${e(state.settings.phone)}</span><span class="quiet">Демо · данные хранятся в этом браузере</span></div></footer>
  <div class="toast-message" id="notice" role="status" ${notice?'':'hidden'}>${notice?`<p class="mb-0">${e(notice)}</p>`:''}</div>
  <dialog class="app-dialog" id="modal" aria-labelledby="modal-heading"></dialog><input type="file" id="backup" accept=".json,application/json" hidden>`;
  if (!route) filterMenu();
  const messages=root.querySelector('.messages');
  if (messages) messages.scrollTop=messages.scrollHeight;
}
function flash(text) {
  notice=text;
  const target=root.querySelector('#notice');
  if (target) {
    target.hidden=false;
    target.innerHTML=`<p class="mb-0">${e(text)}</p>`;
  }
}
function modal(kind,id,manual) {
  const dialog=root.querySelector('#modal');
  const row=manual?get(state,kind==='order'?'orders':'bookings',id):null;
  const initial=kind==='order'&&id&&!manual ? {items:[{id,quantity:1}]} : {};
  dialog.dataset.manual=manual?'1':'';
  dialog.innerHTML=`<div class="dialog-heading"><h2 id="modal-heading">${{order:'Заказать блюда',booking:'Бронирование',question:'Вопрос менеджеру'}[kind]}</h2><button class="close-dialog" type="button" data-action="close" aria-label="Закрыть">×</button></div>${recordForm(kind,state,row??initial,manual)}`;
  syncRecordForm(dialog.querySelector('form'));
  dialog.showModal();
}
function draftSave(data,kind,payload,dialog=current(data,true)) {
  const account=user(data);
  if (!customer(account)) fail('Действие недоступно.');
  let details=null;
  if (kind==='order') details=orderDetails(data,payload);
  if (kind==='booking') {
    if (payload.whole||payload.table) details=bookingDetails(data,payload);
    else if (!availableTables(data,payload).length) fail('Нет свободных столов. Проверьте время и число гостей.');
  }
  if (kind==='question'&&(!payload.text||typeof payload.text!=='string')) fail('Введите вопрос.');
  const id=uid();
  data.drafts.push({id,kind,payload,details,dialogId:dialog.id});
  say(dialog,'system',data.settings.assistant,'Проверьте карточку перед подтверждением.',id);
  return dialog.id;
}
function availableTables(data,payload,ignoreId) {
  const candidates=payload.whole?[{id:''}]:data.tables;
  return candidates.filter(table=>{
    try {bookingDetails(data,{...payload,table:table.id},ignoreId);return true;}
    catch {return false;}
  }).map(table=>table.id);
}
function createRecord(data,kind,payload,details,account,dialog,id) {
  const section=kind==='order'?'orders':kind==='booking'?'bookings':'questions';
  const record={...payload,...details,id,userId:account?.id,dialogId:dialog?.id,customer:payload.customer??account?.name??'',
    contact:payload.contact??(account?.phone||account?.email||''),status:kind==='booking'?'confirmed':'new',createdAt:new Date().toISOString()};
  if (kind==='order') Object.assign(record,{paid:false,channel:dialog?'online':'offline'});
  data[section].push(record);
  addHistory(data,'Запись создана',id,account?.id);
}
function confirmDraft(data,id) {
  const account=user(data);
  if (!account) fail('Войдите, чтобы подтвердить карточку.');
  if (!customer(account)) fail('Действие недоступно.');
  const draft=get(data,'drafts',id);
  const dialog=get(data,'dialogs',draft?.dialogId);
  if (!own(dialog,account)) fail('Карточка недоступна.');
  if (draft.result) return 'Карточка уже подтверждена.';
  const details=draft.kind==='order'?orderDetails(data,draft.payload):draft.kind==='booking'?bookingDetails(data,draft.payload):null;
  if (draft.kind==='order'&&JSON.stringify(details)!==JSON.stringify(draft.details)) {
    draft.details=details;
    return 'Меню изменилось. Проверьте обновлённую карточку и подтвердите ещё раз.';
  }
  const recordId=uid();
  createRecord(data,draft.kind,draft.payload,details,account,dialog,recordId);
  draft.result=recordId;
  say(dialog,'system',data.settings.assistant,'Подтверждено.');
  return 'Карточка подтверждена.';
}
const payloadFrom = fields => {
  const payload={...fields};
  delete payload.selectedOnly;
  return {...payload,whole:fields.whole==='on',quantities:Object.fromEntries(Object.entries(fields)
    .filter(([key])=>key.startsWith('dish-')).map(([key,value])=>[key.slice(5),value]))};
};

async function sendToAi(dialogKey,messageKey) {
  const attempt=uid();
  let started=false;
  let snapshot;
  try {
    snapshot=await update(data=>{
      const dialog=get(data,'dialogs',dialogKey);
      const message=dialog?.messages.find(entry=>entry.id===messageKey);
      if (!own(dialog,user(data))||!message?.ai||message.ai.done||message.ai.pending>Date.now()) return;
      message.ai={attempt,pending:Date.now()+32000};
      started=true;
    });
  } catch (error) {flash(error.message);return;}
  if (!started) return;
  state=snapshot;
  if (location.pathname==='/'&&!root.querySelector('dialog[open]')) render();
  const dialog=get(snapshot,'dialogs',dialogKey);
  const message=dialog.messages.find(entry=>entry.id===messageKey);
  let reply;
  let failure;
  try {reply=await requestReply(snapshot,dialog,message);}
  catch (error) {failure=error.name==='TimeoutError'?'Время ожидания AI истекло.':error.message;}
  try {
    state=await update(data=>{
      const currentDialog=get(data,'dialogs',dialogKey);
      const currentMessage=currentDialog?.messages.find(entry=>entry.id===messageKey);
      if (currentMessage?.ai?.attempt!==attempt) return;
      currentMessage.ai=failure?{error:failure}:{done:true};
      if (failure) return;
      say(currentDialog,'assistant',data.settings.assistant,reply.text);
      if (reply.draft&&own(currentDialog,user(data))) {
        try {draftSave(data,reply.draft.kind,reply.draft.payload,currentDialog);}
        catch (error) {say(currentDialog,'system',data.settings.assistant,'Карточка не подготовлена. '+error.message);}
      }
    });
    if (location.pathname==='/'&&!root.querySelector('dialog[open]')) {
      const text=root.querySelector('.chat-composer textarea')?.value;
      render();
      if (text) root.querySelector('.chat-composer textarea').value=text;
    }
  } catch (error) {flash(error.message);}
}

async function submit1(event) {
  const target=event.target;
  const action=target.dataset.form;
  if (!action) return;
  event.preventDefault();
  const values=Object.fromEntries(new FormData(target));
  const id=target.dataset.id;
  const submitter=event.submitter;
  if (submitter) submitter.disabled=true;
  notice='';
  try {
    let nextUser;
    let nextDialog;
    let destination;
    let aiMessage;
    let password;
    if (values.password&&action!=='login') {
      const salt=uid();
      password={salt,hash:await digest(values.password,salt)};
    }
    if (action==='login') {
      const snapshot=await update();
      const account=snapshot.users.find(item=>!item.deleted&&!item.blocked&&(
        normalize(item.login)===normalize(values.login)||normalize(item.email)===normalize(values.login)||
        (item.phone&&contactKey(item.phone)===contactKey(values.login))));
      if (!account || !(account.demo?values.password==='Demo123!':
        account.hash===await digest(values.password,account.salt))) fail('Проверьте логин и пароль.');
      nextUser=account.id;
      destination=account.role==='kitchen'?'/settings/orders':'/';
    }
    state=await update(data=>{
      if (action==='login') {
        const account=get(data,'users',nextUser);
        if (!account||account.blocked||account.deleted) fail('Аккаунт недоступен.');
        resume(data,nextUser);
      } else if (action==='register'||action==='save-user') {
        const account=user(data);
        if (action==='save-user'&&account?.role!=='admin') fail('Недостаточно прав.');
        const login=normalize(values.login), email=normalize(values.email), phone=contactKey(values.phone);
        if (!login||!values.name.trim()||(!email&&!phone)) fail('Укажите имя, логин и хотя бы один контакт.');
        if (data.users.some(item=>!item.deleted&&item.id!==id&&(
          normalize(item.login)===login||(email&&normalize(item.email)===email)||(phone&&contactKey(item.phone)===phone)))) {
          fail('Логин или контакт уже занят.');
        }
        const previous=get(data,'users',id);
        const role=action==='register'?'client':values.role;
        if (!Object.hasOwn(roles,role)) fail('Неизвестная роль.');
        const blocked=values.blocked==='on';
        if (id&&id===account?.id&&(blocked||role!=='admin')) fail('Свой аккаунт нельзя заблокировать или лишить прав.');
        const updated={name:values.name.trim(),login,email,phone,role,blocked,...(password?{...password,demo:false}:{})};
        if (previous) Object.assign(previous,updated);
        else {
          const newId=uid();
          data.users.push({...updated,id:newId});
          if (action==='register') { resume(data,newId);nextUser=newId;destination='/'; }
        }
      } else if (action==='chat') {
        const dialog=current(data,true);
        const message=values.text.trim();
        if (!message) fail('Введите сообщение.');
        say(dialog,'user',user(data)?.name??'Гость',message);
        aiMessage=uid();
        Object.assign(dialog.messages.at(-1),{id:aiMessage,ai:{}});
        for (const question of data.questions.filter(item=>item.dialogId===dialog.id&&item.status==='waiting')) question.status='working';
        nextDialog=dialog.id;
      } else if (action.startsWith('draft-')) {
        const kind=action.slice(6);
        const payload=payloadFrom(values);
        if (target.closest('dialog')?.dataset.manual) {
          const account=requireStaff(data);
          const section=kind==='order'?'orders':'bookings';
          const item=get(data,section,id);
          if (item && !(section==='orders'?['new','accepted'].includes(item.status):item.status==='confirmed')) fail('Запись уже нельзя изменить.');
          const details=kind==='order'?orderDetails(data,payload):bookingDetails(data,payload,id);
          if (item) { Object.assign(item,payload,details);addHistory(data,'Запись изменена',id,account.id); }
          else createRecord(data,kind,payload,details,account,null,uid());
        } else nextDialog=draftSave(data,kind,payload);
      } else if (action==='save-settings') {
        requireStaff(data);
        new Intl.DateTimeFormat('ru',{timeZone:values.timezone});
        const hours=data.settings.hours.map((_,day)=>{
          const start=values['start'+day],end=values['end'+day];
          if ((start||end)&&(!start||!end||start>=end)) fail('Проверьте часы работы.');
          return [start,end];
        });
        for (const key of Object.keys(data.settings)) if (key!=='hours') data.settings[key]=values[key];
        data.settings.hours=hours;
      } else if (action==='save-dish'||action==='save-service') {
        requireStaff(data);
        const section=action==='save-dish'?'dishes':'services';
        const updated=section==='dishes'?{...values,price:Math.round(Number(values.price)*100),available:values.available==='on'}:values;
        const item=get(data,section,id);
        if (item) Object.assign(item,updated); else data[section].push({...updated,id:uid()});
      } else if (action==='reply'||action==='assign') {
        const account=requireStaff(data);
        const item=get(data,'questions',id);
        if (!item) fail('Обращение недоступно.');
        if (action==='reply') {
          if (!values.reply.trim()) fail('Введите ответ.');
          say(get(data,'dialogs',item.dialogId),'manager',account.name,values.reply.trim());
          if (item.status==='new') item.status='working';
        } else {
          if (values.manager&&!staff(get(data,'users',values.manager))) fail('Менеджер недоступен.');
          item.manager=values.manager;
        }
        addHistory(data,action==='reply'?'Менеджер ответил':'Ответственный изменён',id,account.id);
      }
    });
    if (nextUser) logIn(nextUser);
    if (nextDialog) selectDialog(nextDialog);
    if (destination) go(destination); else render();
    if (aiMessage) void sendToAi(nextDialog,aiMessage);
  } catch (error) {
    const inline=target.querySelector('.form-error');
    if (inline) inline.textContent=error.message; else flash(error.message);
  } finally { if (submitter) submitter.disabled=false; }
}

root.addEventListener('submit',submit);
root.addEventListener('click',async event=>{
  const link=event.target.closest('a[href^="/"]');
  if (link&&!event.ctrlKey&&!event.metaKey&&!event.shiftKey&&!event.altKey) {event.preventDefault();notice='';go(link.pathname);return;}
  const control=event.target.closest('[data-action]');
  if (!control) return;
  const {action,id,manual,section,status}=control.dataset;
  notice='';
  try {
    if (action==='menu') {
      control.setAttribute('aria-expanded',String(root.querySelector('.main-nav').classList.toggle('open')));return;
    }
    if (action==='category') {
      menuFilter.category=id;
      filterMenu();
      root.querySelector('.public-menu').scrollTop=0;
      return;
    }
    if (['order','booking','question'].includes(action)) {modal(action,id,manual);return;}
    if (action==='close') {root.querySelector('#modal').close();return;}
    if (action==='retry-chat') {const dialog=current(state);if (dialog) void sendToAi(dialog.id,id);return;}
    if (action==='check-ai') {
      const response=await fetch('/api/chat',{cache:'no-store',signal:AbortSignal.timeout(5000)});
      const status=await response.json().catch(()=>null);
      flash(status?.configured?'Переменные AI заданы. Отправьте сообщение в чате для проверки ответа.':'AI-чат пока не настроен.');
      return;
    }
    if (action==='logout') {logIn(null);selectDialog(null);guest=uid();sessionStorage.setItem('guest',guest);go('/');return;}
    if (action==='open-dialog') {if (own(get(state,'dialogs',id),user(state))) {selectDialog(id);go('/');}return;}
    if (action==='import') {root.querySelector('#backup').click();return;}
    if (action==='export') {
      const link=document.createElement('a');
      link.href=URL.createObjectURL(new Blob([JSON.stringify(await update(),null,2)],{type:'application/json'}));
      link.download='warm-evening-backup.json';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000);return;
    }
    if (action==='availability') {
      const payload=payloadFrom(Object.fromEntries(new FormData(control.form)));
      const snapshot=await update();
      const free=availableTables(snapshot,payload,control.form.dataset.id);
      control.form.querySelectorAll('input[name="table"]').forEach(input=>{
        input.disabled=payload.whole||!free.includes(input.value);
        if (input.disabled) input.checked=false;
        input.closest('label').querySelector('em').textContent=input.disabled?'Недоступен':'Свободен';
      });
      control.form.querySelector('.availability-result').textContent=free.length?(payload.whole?'Ресторан доступен.':'Свободные столы: '+free.join(', ')):'Нет свободных мест. Проверьте время и число гостей.';
      return;
    }
    if (action==='confirm'&&!user(state)) {go('/login');flash('Войдите, чтобы подтвердить карточку.');return;}
    if (action==='delete'&&!window.confirm('Удалить запись?')) return;
    state=await update(data=>{
      const account=user(data);
      if (action==='new-dialog') {
        selectDialog(createDialog(data,account).id);
      } else if (action==='service') {
        const service=get(data,'services',id);
        if (!service) fail('Услуга недоступна.');
        const dialog=current(data,true);
        say(dialog,'assistant',data.settings.assistant,[service.name,service.description,service.price].filter(Boolean).join('\n'));
        selectDialog(dialog.id);
      } else if (action==='draft-table') {
        const draft=get(data,'drafts',id);
        if (draft?.kind!=='booking'||draft.result||draft.payload.whole||!own(get(data,'dialogs',draft.dialogId),account)) fail('Карточка недоступна.');
        const table=control.dataset.table;
        draft.details=bookingDetails(data,{...draft.payload,table});
        draft.payload.table=table;
      } else if (action==='confirm') notice=confirmDraft(data,id);
      else if (action==='delete') {
        requireStaff(data);
        if (section==='users'&&(account.role!=='admin'||id===account.id)) fail('Действие недоступно.');
        const item=get(data,section,id);
        if (!item) fail('Запись недоступна.');
        if (section==='services') data.services=data.services.filter(row=>row.id!==id);
        else item.deleted=true;
      } else if (action==='pay') {
        requireStaff(data);
        const item=get(data,'orders',id);
        if (!item||item.status==='cancelled') fail('Заказ недоступен.');
        item.paid=!item.paid;
        const description=item.paid?'Оплата отмечена':'Оплата снята';
        addHistory(data,description,id,account.id);
        notify(data,item,description);
      } else if (action==='status') {
        const item=get(data,section,id);
        if (!item||!allowed(item,account,section)||!transitions(section,item,account.role).includes(status)) fail('Статус недоступен.');
        if (section==='bookings') {
          const now=restaurantNow(data.settings.timezone);
          if (status==='completed'&&item.end>now) fail('Бронирование ещё не закончилось.');
          if (status==='cancelled'&&account.role==='client'&&item.start<=now) fail('Бронирование уже началось.');
        }
        item.status=status;
        const description=label(section,status);
        addHistory(data,description,id,account.id);
        if (section!=='questions') notify(data,item,titles[section]+' · '+description);
      }
    });
    render();
  } catch (error) {flash(error.message);}
});
function filter() {
  const filters=Object.fromEntries(['status','date','paid','fulfillment','channel'].map(key=>[key,root.querySelector('[data-filter="'+key+'"]')?.value]));
  const recordText=normalize(root.querySelector('[data-filter="records"]')?.value);
  root.querySelectorAll('.record-card').forEach(item=>{
    item.hidden=Object.entries(filters).some(([key,value])=>value&&item.dataset[key]!==value)||
      !normalize(item.dataset.search).includes(recordText);
  });
}
function filterMenu() {
  const query=normalize(menuFilter.query);
  let visible=0;
  for (const group of root.querySelectorAll('[data-menu-group]')) {
    let matches=0;
    const categoryMatches=!menuFilter.category||group.dataset.menuGroup===menuFilter.category;
    for (const dish of group.querySelectorAll('[data-search]')) {
      dish.hidden=!categoryMatches||!normalize(dish.dataset.search).includes(query);
      if (!dish.hidden) matches++;
    }
    group.hidden=matches===0;
    group.querySelector('.menu-group-title span').textContent=matches;
    visible+=matches;
  }
  for (const control of root.querySelectorAll('.menu-filter')) {
    const selected=control.dataset.id===menuFilter.category;
    control.classList.toggle('active',selected);
    control.setAttribute('aria-pressed',String(selected));
  }
  const empty=root.querySelector('[data-menu-empty]');
  if (empty) empty.hidden=visible>0||(!query&&!menuFilter.category);
}
function filterPicker(form) {
  const query=normalize(form.querySelector('[data-filter="picker"]').value);
  const selectedOnly=form.elements.selectedOnly.checked;
  let visible=0;
  for (const dish of form.querySelectorAll('[data-search]')) {
    dish.hidden=!normalize(dish.dataset.search).includes(query)||(selectedOnly&&Number(dish.querySelector('input').value)<=0);
    if (!dish.hidden) visible++;
  }
  form.querySelector('.picker-empty').hidden=visible>0;
}
function syncRecordForm(form) {
  if (form.dataset.form==='draft-order') {
    const takeaway=form.elements.fulfillment.value==='takeaway';
    form.querySelector('[data-order-table]').hidden=takeaway;
    form.elements.table.disabled=takeaway;
    filterPicker(form);
  } else if (form.dataset.form==='draft-booking') {
    const whole=form.elements.whole.checked;
    form.querySelector('[data-table-plan]').hidden=whole;
    form.querySelector('[data-whole-note]').hidden=!whole;
    for (const input of form.querySelectorAll('input[name="table"]')) {
      input.disabled=whole;
      input.closest('label').querySelector('em').textContent='Выбрать';
    }
  }
}
root.addEventListener('input',event=>{
  const target=event.target;
  const {filter:scope}=target.dataset;
  if (scope==='public') {
    menuFilter.query=target.value;
    filterMenu();
  } else if (scope==='catalog') {
    root.querySelectorAll('[data-search]').forEach(item=>{item.hidden=!normalize(item.dataset.search).includes(normalize(target.value));});
  } else if (scope==='picker'||(target.form?.dataset.form==='draft-order'&&(target.name==='selectedOnly'||target.name.startsWith('dish-')))) {
    filterPicker(target.form);
  }
  if (target.matches('.chat-composer textarea')) {
    target.style.height='auto';
    target.style.height=Math.min(140,target.scrollHeight)+'px';
  }
  if (['records','status','date','paid','fulfillment','channel'].includes(scope)) filter();
});
root.addEventListener('keydown',event=>{
  if (event.target.matches('.chat-composer textarea')&&event.key==='Enter'&&!event.shiftKey&&!event.isComposing) {
    event.preventDefault();
    if (event.target.value.trim()) event.target.form.requestSubmit();
  }
});
root.addEventListener('change',async event=>{
  const {name,form}=event.target;
  if (form?.dataset.form==='draft-booking'&&['start','end','guests','whole'].includes(name)) {
    if (name==='start'&&form.elements.start.value) form.elements.end.value=addHours(form.elements.start.value);
    syncRecordForm(form);
    form.querySelector('.availability-result').textContent='Параметры изменились. Проверьте доступность ещё раз.';
  }
  if (form?.dataset.form==='draft-order'&&name==='fulfillment') {
    syncRecordForm(form);
  }
  if (event.target.id!=='backup'||!event.target.files[0]) return;
  try {
    if (user(state)?.role!=='admin') fail('Импорт доступен администратору.');
    const data=importState(await event.target.files[0].text());
    if (!window.confirm('Заменить текущие локальные записи данными из JSON?')) return;
    state=await update(draft=>Object.assign(draft,data));
    selectDialog(null);logIn(null);notice='Копия загружена. Войдите снова.';go('/login');
  } catch (error) {flash(error.message);}
  finally {event.target.value='';}
});
window.addEventListener('popstate',()=>{notice='';render();});
changes.onmessage=async()=>{
  state=await update();
  if (!root.querySelector('dialog[open]')&&!root.contains(document.activeElement.closest('input,textarea,select'))) render();
};
try {state=await update();render();}
catch {root.textContent='Не удалось открыть хранилище браузера. Проверьте, разрешено ли этому сайту сохранять данные.';}
