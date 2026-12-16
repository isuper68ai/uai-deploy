import seed from './demo-data.json';

const database = new Promise((resolve, reject) => {
  const request = indexedDB.open('warm-evening-demo', 1);
  request.onupgradeneeded = () => request.result.createObjectStore('data');
  request.onsuccess = () => resolve(request.result);
  request.onerror = () => reject(request.error);
});
export const changes = new BroadcastChannel('warm-evening-demo');

export async function update(change) {
  const db = await database;
  return new Promise((resolve, reject) => {
    const transaction = db.transaction('data', change ? 'readwrite' : 'readonly');
    const store = transaction.objectStore('data');
    const request = store.get('state');
    let state;
    let failure;
    request.onsuccess = () => {
      state = request.result ?? structuredClone(seed);
      try {
        if (change) {
          change(state);
          store.put(state, 'state');
        }
      } catch (error) {
        failure = error;
        transaction.abort();
      }
    };
    transaction.onabort = () => reject(failure ?? transaction.error);
    transaction.oncomplete = () => {
      if (change) changes.postMessage('updated');
      resolve(state);
    };
  });
}

export function importState(text) {
  const data = JSON.parse(text);
  const fields = {
    users: ['name','login','role','email','phone'], dishes: ['name','ingredients','weight','category'],
    services: ['name','description','price'], tables: [], dialogs: ['title'],
    orders: ['status','time','fulfillment','customer'], bookings: ['status','start','end','customer'],
    questions: ['status','text'], drafts: ['kind'], history: ['description','time'],
  };
  if (data?.version !== 1 || !data.settings || Object.keys(seed.settings)
    .some(key => key !== 'hours' && typeof data.settings[key] !== 'string')
    || !Array.isArray(data.settings.hours) || data.settings.hours.length !== 7
    || data.settings.hours.some(day => !Array.isArray(day) || day.length !== 2 ||
      day.some(time => typeof time !== 'string' || (time && !/^\d{2}:\d{2}$/.test(time))))) {
    throw new Error('Неверные настройки или версия копии.');
  }
  for (const [key, strings] of Object.entries(fields)) {
    const rows = data[key];
    if (!Array.isArray(rows) || rows.some(row => !row || typeof row.id !== 'string' ||
      strings.some(field => typeof row[field] !== 'string')) ||
      new Set(rows.map(row => row.id)).size !== rows.length) throw new Error('Некорректный раздел: ' + key);
  }
  if (!data.users.some(user => user.role === 'admin' && !user.blocked) ||
    data.users.some(user => !['admin','manager','kitchen','client'].includes(user.role)) ||
    data.tables.some(table => !Number.isInteger(table.capacity) || table.capacity < 1) ||
    data.dishes.some(dish => !Number.isSafeInteger(dish.price) || dish.price < 0) ||
    data.dialogs.some(dialog => !Array.isArray(dialog.messages) ||
      dialog.messages.some(message => typeof message?.text !== 'string' || typeof message?.author !== 'string')) ||
    data.orders.some(order => !Array.isArray(order.items) || order.items.some(item =>
      typeof item?.name !== 'string' || !Number.isSafeInteger(item.price) || !Number.isInteger(item.quantity))) ||
    data.drafts.some(draft => !draft.payload || !['order','booking','question'].includes(draft.kind))) {
    throw new Error('В копии есть некорректные записи.');
  }
  new Intl.DateTimeFormat('ru', {timeZone: data.settings.timezone});
  return data;
}
