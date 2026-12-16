import {roles,statuses,categories,money} from './domain.js';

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
export const form = (action,body,label='Сохранить',id='') =>
  `<form data-form="${action}" data-id="${e(id)}">${body}<button class="btn-primary">${label}</button><p class="form-error" role="alert"></p></form>`;

export function auth(register) {
  return `<section class="shell auth-layout"><div class="auth-story"><h1>Тёплый вечер</h1><p>Учебная версия ресторана</p></div><div class="panel auth-card"><h2>${register?'Регистрация':'Войти'}</h2>
  ${form(register?'register':'login', (register ? field('Имя','name','','text','required') : '') +
  field(register?'Логин':'Логин, телефон или e-mail','login','','text','required') +
  (register ? field('E-mail','email','','email') + field('Телефон','phone','','tel') : '') +
  field('Пароль','password','','password','required minlength="6"'), register?'Зарегистрироваться':'Войти')}
  ${register ? '' : '<p class="quiet">Демо-логины: client, client2, manager, kitchen, admin. Пароль: Demo123!</p>'}</div></section>`;
}
export function home(state, dialog, drafts, canOrder) {
  const {settings,dishes,services} = state;
  return `<section class="hero"><div class="shell hero-content"><div class="hero-copy"><h1>${e(settings.title)}</h1><p>Для вечеров, которые хочется продлить.</p><div class="hero-details"><span>${e(settings.address)}</span><span>${e(settings.phone)}</span></div></div></div></section>
  <div class="shell home-content"><section class="offer-strip"><h2>Мы предлагаем</h2><div class="service-buttons">${services.map(service=>button(service.name,'service',service.id)).join('')}</div></section>
  <div class="home-grid"><section class="chat-panel panel"><div class="chat-header"><div class="assistant-avatar">✦</div><div><h2>${e(settings.assistant)} · ваш администратор</h2><p>Меню, заказы и бронирования</p></div>${button('Новый диалог','new-dialog')}</div>
  ${canOrder ? `<div class="chat-actions">${button('Заказать блюда','order')}${button('Выбрать столик','booking')}${button('Задать вопрос менеджеру','question')}</div>` : ''}
  <div class="messages" role="log">${(dialog?.messages ?? []).map(message=>`<article class="message message-${e(message.role)}"><div class="message-label">${e(message.author)}</div><div class="message-text">${e(message.text)}</div>${message.draft ? drafts(message.draft) : ''}
    ${message.ai?.error?`<p class="message-error">${e(message.ai.error)}</p>${button('Повторить отправку','retry-chat',message.id)}`:
      message.ai?.pending ? (message.ai.pending>Date.now()?'<p class="quiet">Ассистент готовит ответ…</p>':button('Повторить отправку','retry-chat',message.id)) : ''}</article>`).join('') || '<p class="quiet">Выберите услугу, чтобы начать диалог.</p>'}</div>
  <form class="chat-composer" data-form="chat"><textarea name="text" aria-label="Сообщение администратору" placeholder="Напишите сообщение…" maxlength="2000" required></textarea><button class="send-button" aria-label="Отправить">➜</button></form></section>
  <aside class="panel menu-preview"><div class="aside-heading"><h2>К вашему столу</h2></div><label class="search-box"><input data-filter="public" type="search" aria-label="Поиск блюда" placeholder="Найти блюдо или ингредиент"></label>
  <div class="public-menu">${categories.map(category=>`<section><h3>${e(category)}</h3>${dishes.filter(dish=>dish.available&&!dish.deleted&&dish.category===category).map(dish=>`<article class="dish-preview" data-search="${e(dish.name+' '+dish.ingredients+' '+dish.category)}"><div class="dish-title"><h4>${e(dish.name)}</h4><strong>${money(dish.price)}</strong></div><p>${e(dish.ingredients)}</p><div class="dish-bottom">${e(dish.weight)} ${canOrder?button('+','order',dish.id,`aria-label="Добавить ${e(dish.name)}"`):''}</div></article>`).join('')}</section>`).join('')}</div></aside></div></div>`;
}

export function recordForm(kind,state,item={},manual=false) {
  const tables = Object.fromEntries(state.tables.map(table=>[table.id,`№ ${table.id} · ${table.capacity} места`]));
  const customer = manual ? field('Имя клиента','customer',item.customer,'text','required') + field('Контакт','contact',item.contact) : '';
  const comment = text('Комментарий','comment',item.comment,'maxlength="2000"');
  if (kind==='question') return form('draft-question',text('Ваш вопрос','text','','required maxlength="6000"'),'Подготовить обращение');
  if (kind==='order') {
    const quantities = Object.fromEntries((item.items ?? []).map(row=>[row.id,row.quantity]));
    return form('draft-order',customer + `<label class="search-box"><input data-filter="picker" type="search" aria-label="Поиск блюда" placeholder="Поиск блюда"></label><div class="order-picker">${state.dishes.filter(dish=>dish.available&&!dish.deleted)
      .map(dish=>`<label class="picker-line" data-search="${e(dish.name+' '+dish.ingredients)}"><span>${e(dish.name)}<small>${money(dish.price)}</small></span><input type="number" min="0" max="99" name="dish-${e(dish.id)}" value="${e(quantities[dish.id] ?? 0)}"></label>`).join('')}</div>` +
      select('Получение','fulfillment',{hall:'В зале',takeaway:'Навынос'},item.fulfillment) +
      select('Стол','table',tables,item.table) + field('Время исполнения','time',item.time,'datetime-local','required') + comment,
      manual?'Сохранить заказ':'Проверить заказ', item.id);
  }
  const plan = Array.from({length:Math.ceil(state.tables.length/5)}, (_,row)=>
    `<div class="table-row">${state.tables.slice(row*5,row*5+5).map(table=>
      `<label class="table-choice"><input type="radio" name="table" value="${e(table.id)}" ${(item.table??state.tables[0]?.id)===table.id?'checked':''}><span class="table-drawing"><strong>№ ${e(table.id)}</strong><small>${table.capacity} места</small></span></label>`).join('')}</div>`).join('');
  return form('draft-booking',customer + check('Весь ресторан','whole',item.whole) +
    field('Гости','guests',item.guests??2,'number','min="1" max="50" required') +
    field('Начало','start',item.start,'datetime-local','required step="1800"') +
    field('Окончание','end',item.end,'datetime-local','required step="1800"') +
    `<div class="restaurant-plan">${plan}</div>${button('Проверить свободные столы','availability')}<p class="availability-result" role="status"></p>`+comment,
    manual?'Сохранить бронь':'Подготовить бронь',item.id);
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

