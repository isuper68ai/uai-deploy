export const roles = {admin:'Администратор', manager:'Менеджер', kitchen:'Кухня', client:'Клиент'};
export const statuses = {
  orders:{new:'Новый',accepted:'Принят',cooking:'Готовится',ready:'Готов',issued:'Выдан',completed:'Завершён',cancelled:'Отменён'},
  bookings:{confirmed:'Подтверждена',completed:'Завершена',cancelled:'Отменена'},
  questions:{new:'Новый',working:'В работе',waiting:'Ожидает ответа клиента',done:'Исполнен'},
};
export const categories = ['Закуски','Салаты','Супы','Горячие блюда','Гарниры','Десерты','Напитки','Другое'];
export const uid = () => crypto.randomUUID();
export const fail = text => { throw new Error(text); };
export const money = cents => (cents / 100).toLocaleString('ru-RU', {style:'currency',currency:'RUB'});
export const normalize = text => String(text ?? '').trim().toLowerCase();
export const contactKey = text => normalize(text).replace(/[^\d+]/g, '').replace(/^8(?=\d{10}$)/, '+7').replace(/^7(?=\d{10}$)/,'+7');

export function restaurantNow(timezone) {
  const parts = new Intl.DateTimeFormat('sv-SE', {
    timeZone: timezone, dateStyle:'short', timeStyle:'short', hourCycle:'h23',
  }).format(new Date());
  return parts.replace(' ', 'T');
}

function checkTime(state, start, end = start) {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(start) || start <= restaurantNow(state.settings.timezone)
      || end.slice(0,10) !== start.slice(0,10)) fail('Выберите будущий интервал в пределах одного дня.');
  const day = new Date(start.slice(0,10) + 'T12:00Z').getUTCDay();
  const [opens, closes] = state.settings.hours[(day + 6) % 7] ?? [];
  if (!opens || !closes || start.slice(11) < opens || end.slice(11) > closes || start.slice(11) >= closes) {
    fail('Выбранное время вне часов работы ресторана.');
  }
}

export function orderDetails(state, form) {
  checkTime(state, form.time);
  if (!['hall','takeaway'].includes(form.fulfillment)) fail('Выберите способ получения.');
  if (form.fulfillment === 'hall' && !state.tables.some(table => table.id === form.table)) fail('Выберите стол.');
  const items = Object.entries(form.quantities ?? {}).filter(([,quantity]) => Number(quantity) !== 0)
    .map(([id, value]) => {
      const dish = state.dishes.find(item => item.id === id && item.available && !item.deleted);
      const quantity = Number(value);
      if (!dish || !Number.isInteger(quantity) || quantity < 1 || quantity > 99) fail('Проверьте доступность и количество блюд.');
      return {id, name:dish.name, price:dish.price, quantity};
    });
  if (!items.length) fail('Добавьте блюдо в заказ.');
  return {items, total:items.reduce((sum,item) => sum + item.price * item.quantity,0)};
}

export function bookingDetails(state, form, ignoreId) {
  checkTime(state, form.start, form.end);
  if (form.end <= form.start || ![form.start,form.end].every(value => /:(00|30)$/.test(value))) {
    fail('Выберите начало и окончание с шагом 30 минут.');
  }
  const guests = Number(form.guests);
  const capacity = form.whole ? 50 : state.tables.find(table => table.id === form.table)?.capacity;
  if (!capacity || !Number.isInteger(guests) || guests < 1 || guests > capacity) fail('Проверьте стол и число гостей.');
  if (state.bookings.some(item => item.id !== ignoreId && item.status === 'confirmed' && item.start < form.end &&
      item.end > form.start && (form.whole || item.whole || item.table === form.table))) fail('Это время уже занято.');
  return {guests, table:form.whole ? '' : form.table};
}

export function transitions(section, item, role) {
  if (section === 'orders') {
    const next = {new:'accepted',accepted:'cooking',cooking:'ready',ready:item.fulfillment === 'hall' ? 'completed' : 'issued',issued:'completed'};
    if (role === 'client') return item.status === 'new' ? ['cancelled'] : [];
    if (role === 'kitchen') return next[item.status] && next[item.status] !== 'completed' ? [next[item.status]] : [];
    return next[item.status] ? [next[item.status],'cancelled'] : [];
  }
  if (section === 'bookings') return item.status === 'confirmed'
    ? (role === 'client' ? ['cancelled'] : ['completed','cancelled']) : [];
  return role === 'client' ? [] : Object.keys(statuses.questions).filter(status => status !== item.status);
}

export function addHistory(state, description, itemId, userId) {
  state.history.push({id:uid(), itemId, userId, description, time:new Date().toISOString()});
}
