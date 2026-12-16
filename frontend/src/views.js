import {roles,statuses,categories,money,restaurantNow} from './domain.js';

export const escape = value => String(value ?? '').replace(/[&<>"']/g, char =>
  ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[char]);
const e = escape;
export const options = (values, selected) => Object.entries(values).map(([id,label]) =>
  `<option value="${e(id)}" ${id === selected ? 'selected' : ''}>${e(label)}</option>`).join('');
export const button = (label, action, id = '', extra = '') =>
  `<button type="button" class="btn-secondary" data-action="${action}" data-id="${e(id)}" ${extra}>${e(label)}</button>`;
export const field = (label,name,value='',type='text',attrs='') =>
  `<label class="field"><span class="field-label">${label}</span><input name="${name}" type="${type}" value="${e(value)}" ${attrs}></label>`;
const select = (label,name,values,value) =>
  `<label class="field"><span class="field-label">${label}</span><select name="${name}">${options(values,value)}</select></label>`;
const text = (label,name,value='',attrs='') =>
  `<label class="field"><span class="field-label">${label}</span><textarea name="${name}" ${attrs}>${e(value)}</textarea></label>`;
const check = (label,name,on=false) => `<label class="check-label"><input type="checkbox" name="${name}" ${on?'checked':''}> ${label}</label>`;
export const form = (action,body,label='Сохранить',id='',buttonClass='') =>
  `<form data-form="${action}" data-id="${e(id)}">${body}<button class="btn-primary ${buttonClass}">${label}</button><p class="form-error" role="alert"></p></form>`;

export function auth(register,title) {
  return `<section class="shell auth-layout"><div class="auth-story"><span class="eyebrow light">ДОБРО ПОЖАЛОВАТЬ</span><h1>Ваш вечер.<br>Ваши планы.<br>Всё под рукой.</h1><p>Сохраняйте диалоги, бронируйте любимый столик и следите за заказами.</p></div>
  <div class="panel auth-card"><span class="eyebrow">${e(title)}</span><h2>${register?'Давайте знакомиться':'С возвращением'}</h2>
  <p class="quiet">${register?'Создайте аккаунт клиента. Текущий диалог сохранится.':'Войдите по логину, телефону или e-mail.'}</p>
  ${form(register?'register':'login', (register ? field('Имя','name','','text','required') : '') +
  field(register?'Логин':'Логин, телефон или e-mail','login','','text','required autocomplete="username"') +
  (register ? field('E-mail','email','','email') + field('Телефон','phone','','tel') : '') +
  field('Пароль','password','','password',register?'required minlength="6" autocomplete="new-password"':'required autocomplete="current-password"'), register?'Зарегистрироваться':'Войти','','w-100')}
  <p class="auth-switch">${register?'Уже знакомы? <a href="/login">Войти</a>':'Ещё нет аккаунта? <a href="/register">Зарегистрироваться</a>'}</p></div></section>`;
}
export function home(state, dialog, drafts, canOrder, signedIn, menuFilter) {
  const {settings,dishes,services} = state;
  const groups = categories.map(category=>[category,dishes.filter(dish=>dish.available&&!dish.deleted&&dish.category===category)])
    .filter(([,items])=>items.length);
  const greeting = `Здравствуйте! Меня зовут ${settings.assistant}, я администратор ресторана. Помогу выбрать блюда или найти уютный столик. Что планируете?`;
  return `<section class="hero" aria-labelledby="hero-title"><div class="shell hero-content"><div class="hero-copy"><span class="eyebrow light">ХОРОШАЯ ЕДА. ТЁПЛЫЕ ВСТРЕЧИ.</span>
  <h1 id="hero-title">${e(settings.title)}</h1><p>Для вечеров, которые хочется продлить.<br>Выбирайте любимое — об остальном позаботимся.</p>
  <div class="hero-details"><span><span aria-hidden="true">⌖</span> ${e(settings.address)}</span><span>${e(settings.phone)}</span></div></div>
  <div class="hero-note"><span class="small-star" aria-hidden="true">✦</span><span>Ваш столик<br>уже ждёт</span><small>Ужин · встречи · особенные поводы</small></div></div></section>
  <div class="shell home-content"><section class="offer-strip"><span class="eyebrow">С ЧЕГО НАЧНЁМ?</span><h2>Хороший вечер — в один клик</h2>
  <div class="service-buttons">${services.map(service=>`<button type="button" class="service-button" data-action="service" data-id="${e(service.id)}">${e(service.name)}<span aria-hidden="true">✦</span></button>`).join('')}</div></section>
  <div class="home-grid"><section class="chat-panel panel" aria-labelledby="chat-title"><div class="chat-header"><div class="assistant-avatar" aria-hidden="true">✦</div><div><h2 id="chat-title">${e(settings.assistant)} · ваш администратор</h2><p>Меню, столики и немного заботы</p></div>
  ${signedIn?'<a class="text-button chat-history-link" href="/my/dialogs">Все диалоги</a>':''}<button type="button" class="text-button" data-action="new-dialog">Новый диалог</button></div>
  ${canOrder ? '<div class="chat-actions"><button type="button" class="small-action" data-action="order">Заказать блюда</button><button type="button" class="small-action" data-action="booking">Выбрать столик</button><button type="button" class="small-action" data-action="question">Задать вопрос менеджеру</button></div>' : ''}
  <div class="messages" role="log" aria-label="История диалога"><article class="message message-assistant"><div class="message-label">${e(settings.assistant)}</div><div class="message-text">${e(greeting)}</div></article>
  ${(dialog?.messages ?? []).map(message=>`<article class="message message-${e(message.role)}"><div class="message-label">${e(message.author)}</div><div class="message-text">${e(message.text)}</div>${message.draft ? drafts(message.draft) : ''}
    ${message.ai?.error?`<p class="message-error">${e(message.ai.error)}</p>${button('Повторить отправку','retry-chat',message.id)}`:
      message.ai?.pending ? (message.ai.pending>Date.now()?'<p class="quiet">Ассистент готовит ответ…</p>':button('Повторить отправку','retry-chat',message.id)) : ''}</article>`).join('')}</div>
  <form class="chat-composer" data-form="chat"><textarea name="text" rows="1" aria-label="Сообщение администратору" placeholder="Напишите сообщение…" maxlength="2000" required></textarea><button class="send-button" aria-label="Отправить"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m3 3 18 9-18 9 4-9-4-9Zm4 9h14" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/></svg></button></form>
  <p class="chat-footnote">Администратор может ошибаться. Перед оформлением проверьте карточку заказа или брони.</p></section>
  <aside class="discovery-column"><section class="panel menu-preview" aria-labelledby="menu-title"><div class="aside-heading"><span class="eyebrow">СДЕЛАНО С ДУШОЙ</span><h2 id="menu-title">К вашему столу</h2><p>Выберите блюдо или спросите совета у администратора.</p></div>
  <label class="search-box"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10" cy="10" r="6"/><path d="m15 15 5 5"/></svg><input data-filter="public" type="search" value="${e(menuFilter.query)}" aria-label="Поиск блюда" placeholder="Найти блюдо или ингредиент"></label>
  <div class="menu-filters" role="group" aria-label="Разделы меню">${['',...groups.map(([category])=>category)].map(category=>`<button type="button" class="menu-filter" data-action="category" data-id="${e(category)}" aria-pressed="false">${e(category||'Все')}</button>`).join('')}</div>
  <div class="public-menu">${groups.map(([category,items])=>`<section class="menu-group" data-menu-group="${e(category)}"><h3 class="menu-group-title">${e(category)} <span>${items.length}</span></h3>${items.map(dish=>`<article class="dish-preview" data-search="${e(dish.name+' '+dish.ingredients+' '+dish.category)}"><div class="dish-title"><h4>${e(dish.name)}</h4><strong>${money(dish.price)}</strong></div><p>${e(dish.ingredients)}</p><div class="dish-bottom"><span>${e(dish.weight)}</span> ${canOrder?`<button type="button" class="dish-add" data-action="order" data-id="${e(dish.id)}" aria-label="Добавить ${e(dish.name)}">+</button>`:''}</div></article>`).join('')}</section>`).join('') || '<p class="quiet p-3">Меню пока не заполнено.</p>'}</div>
  <p class="quiet p-3" data-menu-empty hidden>Ничего не найдено.</p></section>
  <div class="care-note"><span aria-hidden="true">✧</span><div><h3>Есть особые пожелания?</h3><p>Расскажите об аллергиях и предпочтениях. Состав блюд уточняйте у менеджера.</p></div></div></aside></div></div>`;
}

export function recordForm(kind,state,item={},manual=false) {
  const tomorrow = new Date(restaurantNow(state.settings.timezone).slice(0,10)+'T19:00Z');
  tomorrow.setUTCDate(tomorrow.getUTCDate()+1);
  const defaultTime = tomorrow.toISOString().slice(0,16);
  const tables = Object.fromEntries(state.tables.map(table=>[table.id,`№ ${table.id} · ${table.capacity} места`]));
  const customer = manual ? field('Имя клиента','customer',item.customer,'text','required') + field('Контакт','contact',item.contact) : '';
  const comment = text('Комментарий','comment',item.comment,'maxlength="2000"');
  if (kind==='question') return form('draft-question',text('Ваш вопрос','text','','required maxlength="6000"'),'Подготовить обращение');
  if (kind==='order') {
    const quantities = Object.fromEntries((item.items ?? []).map(row=>[row.id,row.quantity]));
    return form('draft-order',customer + `<div class="order-picker-tools"><label class="field"><span class="field-label">Поиск блюда</span><input data-filter="picker" type="search" placeholder="Название, ингредиент или вид"></label>
      ${check('Только выбранные блюда','selectedOnly')}</div><div class="order-picker">${state.dishes.filter(dish=>dish.available&&!dish.deleted)
      .map(dish=>`<label class="picker-line" data-search="${e(dish.name+' '+dish.ingredients+' '+dish.category)}"><span>${e(dish.name)}<small>${e(dish.weight)} · ${money(dish.price)}</small></span><input type="number" min="0" max="99" name="dish-${e(dish.id)}" value="${e(quantities[dish.id] ?? 0)}"></label>`).join('')}</div>
      <p class="quiet picker-empty" hidden>Нет подходящих блюд.</p><div class="form-grid">${select('Получение','fulfillment',{hall:'В зале',takeaway:'Навынос'},item.fulfillment)}
      <div data-order-table>${select('Номер столика','table',tables,item.table)}</div></div>` +
      field('Планируемое время исполнения','time',item.time??defaultTime,'datetime-local','required') + comment +
      (manual?'':'<p class="quiet">Сначала покажем итоговую карточку. Заказ создаётся только после подтверждения.</p>'),
      manual?'Сохранить заказ':'Проверить заказ', item.id);
  }
  const plan = Array.from({length:Math.ceil(state.tables.length/5)}, (_,row)=>
    `<div class="table-row">${state.tables.slice(row*5,row*5+5).map(table=>
      `<label class="table-choice"><input type="radio" name="table" value="${e(table.id)}" ${item.table===table.id?'checked':''}><span class="table-drawing"><strong>№ ${e(table.id)}</strong><small>${table.capacity} места</small><em>Выбрать</em></span></label>`).join('')}</div>`).join('');
  return form('draft-booking',customer + `<div class="booking-kind">${check('Забронировать весь ресторан','whole',item.whole)}<small>Для праздников и встреч до 50 гостей. Выбор столиков не требуется.</small></div>
    <div class="form-grid">${field('Начало','start',item.start??defaultTime,'datetime-local','required step="1800"')}
    ${field('Окончание','end',item.end??addHours(defaultTime),'datetime-local','required step="1800"')}</div>` +
    field('Количество гостей','guests',item.guests??2,'number','min="1" max="50" required') +
    `<div data-table-plan><div class="plan-heading"><h3>Выберите столик</h3><span>Вход в зал</span></div>
    <div class="restaurant-plan" role="group" aria-label="План ресторана"><div class="window-line">ПАНОРАМНЫЕ ОКНА</div>${plan}
    <div class="plan-legend"><span>Кремовый — свободен</span><span>Жёлтый — выбран</span><span>Серый — занят / мало мест</span></div></div></div>
    <p class="notice" data-whole-note hidden>Будет забронирован весь ресторан.</p>
    ${button('Проверить свободные места','availability')}<p class="availability-result quiet" role="status">Доступность проверяется для выбранного времени.</p>`+comment,
    manual?'Сохранить бронь':'Подготовить бронь',item.id);
}
export function addHours(value) {
  const date=new Date(value+'Z');
  date.setUTCHours(date.getUTCHours()+2);
  return Number.isNaN(date.getTime())?'':date.toISOString().slice(0,16);
}

export function editor(section,item={}) {
  const name = field('Название','name',item.name,'text','required');
  if (section==='services') return form('save-service',name + text('Описание','description',item.description,'required') +
    field('Стоимость','price',item.price),'Сохранить',item.id);
  if (section==='dishes') return form('save-dish',name + text('Ингредиенты','ingredients',item.ingredients) +
    field('Масса','weight',item.weight) + field('Цена, ₽','price',item.price===undefined?'':item.price/100,'number','min="0" max="1000000" step="0.01" required') +
    select('Категория','category',Object.fromEntries(categories.map(value=>[value,value])),item.category) +
    check('Доступно','available',item.available??true),'Сохранить',item.id);
  return form('save-user',field('Имя','name',item.name,'text','required') + field('Логин','login',item.login,'text','required') +
    field('Электронная почта','email',item.email,'email') + field('Телефон','phone',item.phone,'tel') +
    field('Пароль','password','','password',item.id?'minlength="6"':'minlength="6" required') +
    select('Роль','role',roles,item.role??'client') + check('Заблокирован','blocked',item.blocked),'Сохранить',item.id);
}

export function settings(settings) {
  const fields = [['Название','title'],['Адрес','address'],['Телефон','phone'],['Часовой пояс','timezone'],['Имя ассистента','assistant']];
  return form('save-settings',fields.map(([label,key])=>field(label,key,settings[key],'text','required')).join('') +
    text('Системный промпт','prompt',settings.prompt) +
    settings.hours.map(([start,end],day)=>`<div class="form-grid"><div>${field('Открытие · '+['Пн','Вт','Ср','Чт','Пт','Сб','Вс'][day],'start'+day,start,'time')}</div><div>${field('Закрытие','end'+day,end,'time')}</div></div>`).join(''));
}

export function label(section,status) {
  return statuses[section]?.[status] ?? status;
}

