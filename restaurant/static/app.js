'use strict';
const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const csrf = $('meta[name="csrf-token"]').content;
const zone = document.body.dataset.timezone || 'Europe/Samara';
const money = value => (value / 100).toLocaleString('ru-RU', {minimumFractionDigits: 2, maximumFractionDigits: 2}) + ' ₽';
const dateText = value => { try {return new Date(value).toLocaleString('ru-RU', {timeZone: zone, day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'});} catch {return value;} };
function element(tag, className, text) { const node = document.createElement(tag); if (className) node.className = className; if (text !== undefined) node.textContent = text; return node; }
let toastTimer;
function toast(text) { const box = $('#toast'); box.textContent = text; box.hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => box.hidden = true, 6500); }
async function api(url, payload, method = 'POST') {
  let response;
  try {response = await fetch(url, {method, headers: {'Content-Type': 'application/json','X-CSRF-Token': csrf}, credentials: 'same-origin', ...(method === 'GET' ? {} : {body:JSON.stringify(payload || {})})});}
  catch {throw new Error('Нет соединения с приложением. Проверьте, что сервер запущен.');}
  let result;
  try {result = await response.json();} catch {throw new Error('Сервер не смог обработать запрос. Обновите страницу и повторите попытку.');}
  if (!response.ok) {const error = new Error(result.error || 'Не удалось выполнить действие.'); error.result = result; error.status = response.status; throw error;}
  return result;
}

$('.mobile-menu')?.addEventListener('click', event => {const open = $('#main-nav').classList.toggle('open'); event.currentTarget.setAttribute('aria-expanded', String(open));});
$$('form[data-confirm]').forEach(form => form.addEventListener('submit', event => {if (!confirm(form.dataset.confirm)) event.preventDefault();}));
$$('[data-confirm-button]').forEach(button => button.addEventListener('click', event => {if (!confirm(button.dataset.confirmButton)) event.preventDefault();}));
$$('[data-api-cancel]').forEach(button => button.addEventListener('click', async () => {if (!confirm('Отменить? Это действие нельзя отменить.')) return; button.disabled = true; try {await api(button.dataset.apiCancel); location.reload();} catch(error) {toast(error.message); button.disabled = false;}}));
$$('[data-open]').forEach(button => button.addEventListener('click', () => document.getElementById(button.dataset.open).showModal()));
$$('.close-dialog').forEach(button => button.addEventListener('click', () => button.closest('dialog').close()));
$$('dialog').forEach(dialog => dialog.addEventListener('click', event => {if (event.target === dialog) {const rect = dialog.getBoundingClientRect(); if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();}}));

const menuSearch = $('#public-menu-search');
let selectedCategory = '';
function filterPublicMenu() { const query=(menuSearch?.value || '').trim().toLocaleLowerCase('ru-RU'); let count=0; $$('[data-menu-group]').forEach(group=>{let visible=0; $$('.dish-preview',group).forEach(item=>{item.hidden=!( (!selectedCategory || group.dataset.category===selectedCategory) && item.dataset.search.includes(query)); if(!item.hidden){visible++;count++;}}); group.hidden=visible===0;}); const empty=$('#menu-no-results'); if(empty) empty.hidden=count!==0; }
menuSearch?.addEventListener('input',filterPublicMenu);
$$('.menu-filter').forEach(button=>button.addEventListener('click',()=>{selectedCategory=button.dataset.category; $$('.menu-filter').forEach(item=>{const active=item===button; item.classList.toggle('active',active); item.setAttribute('aria-pressed',String(active));}); filterPublicMenu();}));
$$('[data-add-dish]').forEach(button => button.addEventListener('click', () => {const input = $(`[data-dish-id="${button.dataset.addDish}"]`); input.value = Math.min(99, Number(input.value) + 1); input.dispatchEvent(new Event('input',{bubbles:true})); $('#order-dialog').showModal();}));
$$('.order-picker-tools').forEach(tools=>{
  const form=tools.closest('form'), search=$('[data-picker-search]',tools), selected=$('[data-picker-selected]',tools);
  function filterPicker() {const query=search.value.trim().toLocaleLowerCase('ru-RU'); let count=0; $$('[data-picker-row]',form).forEach(row=>{row.hidden=!row.dataset.search.includes(query) || (selected.checked && Number($('input[type="number"]',row).value)<=0); if(!row.hidden) count++;}); const empty=$('.picker-empty',form); if(empty) empty.hidden=count>0;}
  search.addEventListener('input',filterPicker); selected.addEventListener('change',filterPicker);
  $$('[data-picker-row] input[type="number"]',form).forEach(input=>input.addEventListener('input',filterPicker));
  filterPicker();
});
$('#order-draft-form [name="fulfillment"]')?.addEventListener('change', event => {$('#order-table-field').hidden = event.target.value === 'takeaway';});

function localInput(date) {const pad = n => String(n).padStart(2,'0'); return `${date.getFullYear()}-${pad(date.getMonth()+1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;}
$$('.booking-editor').forEach(editor => {
  const whole = $('[name="whole"]', editor), start = $('[name="start_at"]', editor), end = $('[name="end_at"]', editor);
  const guests = $('[name="guests"]', editor);
  function kindChanged() {const all = whole.checked; $('.table-selector',editor).hidden = all; $('.whole-restaurant-note',editor).hidden = !all; guests.max = all ? '50' : '6'; $$('[name="table_id"]',editor).forEach(input => input.required = !all); $('.availability-result',editor).textContent='Проверьте доступность для выбранного времени и числа гостей.';}
  function setDefaultEnd() {if (start.value && !end.value) {const date = new Date(start.value); date.setHours(date.getHours()+2); end.value = localInput(date);}}
  kindChanged(); setDefaultEnd(); whole.addEventListener('change',kindChanged);
  start.addEventListener('change', () => {if (start.value) {const date = new Date(start.value); date.setHours(date.getHours()+2); end.value = localInput(date);} $('.availability-result',editor).textContent = 'Время изменилось. Проверьте доступность ещё раз.';});
  guests.addEventListener('change', () => $('.availability-result',editor).textContent = 'Количество гостей изменилось. Проверьте доступность.');
  $('.availability-check',editor).addEventListener('click', async event => {
    const button = event.currentTarget, output = $('.availability-result',editor); button.disabled = true;
    try {
      const result = await api('/api/availability', {start_at:start.value,end_at:end.value,guests:guests.value,whole:whole.checked,exclude:editor.dataset.editId || null});
      result.tables.forEach(table => {const input = $(`[name="table_id"][value="${table.id}"]`,editor); input.disabled = !table.available; if (input.disabled) input.checked = false; $('em',input.parentElement).textContent = table.available ? 'Свободен' : 'Занят / мало мест';});
      output.textContent = whole.checked ? (result.whole_available ? 'Весь ресторан свободен на выбранное время.' : 'На это время уже есть бронирование. Весь ресторан недоступен.') : 'План обновлён. Выберите свободный столик подходящей вместимости.';
    } catch(error) {output.textContent = error.message;}
    finally {button.disabled = false;}
  });
});

const chat = $('#chat-app');
if (chat) {
  let conversationId = Number(chat.dataset.conversationId), busy = false, lastSignature = '';
  const messages = $('#messages'), prompt = $('#prompt'), send = $('.send-button'), notice = $('#chat-notice');
  function draftCard(draft) {
    const card = element('div','draft-card'), payload = draft.payload;
    card.append(element('h3','', {order:'Ваш заказ',booking:'Ваше бронирование',question:'Вопрос менеджеру'}[draft.kind]));
    if (draft.kind === 'order') {
      const list = element('ul'); payload.items.forEach(item => list.append(element('li','',`${item.name} × ${item.quantity} — ${money(item.price*item.quantity)}`))); card.append(list);
      card.append(element('p','',`Получение: ${payload.fulfillment === 'hall' ? 'В зале, стол № '+payload.table_id : 'Навынос'}`), element('p','',`К ${dateText(payload.planned_at)}`), element('p','',`Итого: ${money(payload.total)}`));
    } else if (draft.kind === 'booking') {
      card.append(element('p','booking-table-caption',payload.whole ? 'Весь ресторан' : payload.table_id ? `Выбран стол № ${payload.table_id}` : 'Выберите столик на плане'),element('p','',`Гостей: ${payload.guests}`), element('p','',`${dateText(payload.start_at)} — ${dateText(payload.end_at)}`));
      if(!payload.whole && !draft.confirmed_id) {
        const plan=element('div','inline-floor-plan'); plan.setAttribute('role','group'); plan.setAttribute('aria-label','План зала: два ряда по пять столиков');
        plan.append(element('div','window-line','ПАНОРАМНЫЕ ОКНА'));
        for(let rowNo=1;rowNo<=2;rowNo++) {
          const row=element('div','inline-table-row'); row.setAttribute('aria-label',`Ряд ${rowNo}`);
          (payload.tables||[]).filter(table=>table.row_no===rowNo).forEach(table=>{
            const selected=Number(payload.table_id)===table.id;
            const button=element('button','inline-table'+(selected?' selected':'')); button.type='button'; button.disabled=!table.available;
            button.setAttribute('aria-pressed',String(selected)); button.setAttribute('aria-label',`Стол № ${table.id}, ${table.capacity} места, ${table.available?'свободен':'занят или недостаточно мест'}`);
            button.append(element('strong','',`№ ${table.id}`),element('span','',`${table.capacity} места`),element('small','',selected?'Выбран':table.available?'Свободен':'Недоступен'));
            button.addEventListener('click',async()=>{button.disabled=true; try {await api(`/api/drafts/${encodeURIComponent(draft.token)}/table`,{table_id:table.id}); await refresh();} catch(error){toast(error.message); await refresh(); button.disabled=!table.available;}});
            row.append(button);
          });
          plan.append(row);
        }
        plan.append(element('p','quiet','Нажмите на свободный столик. Доступность проверяется повторно при подтверждении.')); card.append(plan);
        if(draft.availability_error) card.append(element('p','message-error',draft.availability_error));
      }
    } else {card.append(element('p','',payload.question));}
    if (payload.comment) card.append(element('p','',`Пожелания: ${payload.comment}`));
    if (draft.confirmed_id) {card.append(element('div','draft-confirmed',`Подтверждено · № ${draft.confirmed_id}`));}
    else if (chat.dataset.authenticated !== 'true') {
      card.append(element('p','quiet','Для оформления войдите или зарегистрируйтесь. Диалог сохранится.'));
      const link = element('a','btn-primary','Войти и продолжить'); link.href='/login'; card.append(link);
    } else {
      const button = element('button','btn-primary',{order:'Подтвердить заказ',booking:'Подтвердить бронирование',question:'Передать менеджеру'}[draft.kind]); button.type='button';
      if(draft.kind==='booking' && !payload.whole && !payload.table_id) {button.disabled=true; button.textContent='Сначала выберите столик на плане';}
      button.addEventListener('click',async () => {button.disabled=true; try {await api(`/api/drafts/${encodeURIComponent(draft.token)}/confirm`); await refresh(); toast('Готово. Подтверждение сохранено.');} catch(error) {toast(error.message); await refresh(); button.disabled=false;}}); card.append(button);
    }
    return card;
  }
  function renderMessage(item) {
    const node = element('article','message message-'+item.role);
    const role = {user:'Вы',assistant:(chat.dataset.assistantName || 'Анастасия')+' · администратор',manager:'Менеджер'+(item.author_name ? ' · '+item.author_name : ''),system:'Система'}[item.role] || 'Сообщение';
    node.append(element('div','message-label',role+' · '+dateText(item.created_at)),element('div','message-text',item.content));
    if (item.draft) node.append(draftCard(item.draft));
    if (item.metadata.state === 'pending') node.append(element('div','quiet mt-2','Готовим ответ…'));
    if (item.metadata.state === 'failed') {node.append(element('div','message-error',item.metadata.error)); const retry = element('button','text-button','Повторить запрос'); retry.type='button'; retry.addEventListener('click',() => sendMessage(null,item.id)); node.append(retry);}
    return node;
  }
  async function refresh() {
    try {
      const result = await api(`/api/chat?conversation_id=${conversationId}`,null,'GET');
      const signature = JSON.stringify(result.messages);
      if (signature === lastSignature) return;
      const follow = messages.scrollHeight-messages.scrollTop-messages.clientHeight < 100 || !lastSignature;
      lastSignature=signature; messages.replaceChildren(...result.messages.map(renderMessage)); if (follow) messages.scrollTop=messages.scrollHeight;
    } catch(error) {notice.textContent=error.message; notice.hidden=false;}
  }
  async function sendMessage(text,retryId) {
    if (busy) return;
    busy=true; send.disabled=true; notice.hidden=false; notice.textContent='Администратор готовит ответ. Обычно это занимает несколько секунд.';
    if (!retryId) {
      prompt.value='';
      const pending=element('article','message message-user');
      pending.append(element('div','message-label','Вы · отправляется'),element('div','message-text',text));
      messages.append(pending); messages.scrollTop=messages.scrollHeight;
    }
    const sending = api('/api/chat/send',{conversation_id:conversationId, ...(retryId ? {retry_id:retryId} : {message:text})});
    try {await sending; notice.hidden=true;}
    catch(error) {notice.textContent=error.message;}
    finally {busy=false; send.disabled=false; await refresh(); if (!retryId) prompt.focus();}
  }
  $('#chat-form').addEventListener('submit',event => {event.preventDefault(); const text=prompt.value.trim(); if(text) sendMessage(text);});
  prompt.addEventListener('keydown',event => {if(event.key==='Enter' && !event.shiftKey && !event.isComposing) {event.preventDefault(); $('#chat-form').requestSubmit();}});
  prompt.addEventListener('input',() => {prompt.style.height='auto'; prompt.style.height=Math.min(140,prompt.scrollHeight)+'px';});
  $('#new-chat').addEventListener('click',async () => {if (busy) return toast('Дождитесь завершения текущего запроса.'); try {const result=await api('/api/chat/new'); conversationId=result.conversation_id; lastSignature=''; history.replaceState(null,'','/'); notice.hidden=true; await refresh();} catch(error){toast(error.message);}});
  $$('[data-service]').forEach(button => button.addEventListener('click',async () => {button.disabled=true; try {await api('/api/chat/service',{conversation_id:conversationId,service_id:Number(button.dataset.service)}); await refresh(); messages.scrollTop=messages.scrollHeight;} catch(error){toast(error.message);} finally{button.disabled=false;}}));
  function draftForm(formId,kind,build) {const form=document.getElementById(formId); form.addEventListener('submit',async event => {event.preventDefault(); const button=$('button[type="submit"]',form), errorBox=$('.form-error',form); button.disabled=true; errorBox.textContent=''; try {const payload=build(form); await api('/api/drafts',{conversation_id:conversationId,kind,payload}); form.closest('dialog').close(); await refresh(); messages.scrollTop=messages.scrollHeight;} catch(error){errorBox.textContent=error.message;} finally{button.disabled=false;}});}
  draftForm('order-draft-form','order',form => {const values=Object.fromEntries(new FormData(form)); values.items=$$('[data-dish-id]',form).filter(input=>Number(input.value)>0).map(input=>({dish_id:Number(input.dataset.dishId),quantity:Number(input.value)})); return values;});
  draftForm('booking-draft-form','booking',form => {const values=Object.fromEntries(new FormData(form)); values.whole=$('[name="whole"]',form).checked; return values;});
  draftForm('question-draft-form','question',form=>Object.fromEntries(new FormData(form)));
  refresh(); setInterval(()=>{if(!document.hidden) refresh();},5000);
}

const keyForm=$('#api-key-form');
if (keyForm) {
  async function keyAction(check) {const buttons=$$('button',keyForm), output=$('.key-result',keyForm); buttons.forEach(b=>b.disabled=true); output.textContent=check ? 'Проверяем подключение…' : 'Сохраняем…'; try {const result=await api(check ? '/admin/key/check' : '/admin/key',{api_key:$('#api_key').value}); output.textContent=result.message; if(!check) $('#api_key').value='';} catch(error){output.textContent=error.message;} finally{buttons.forEach(b=>b.disabled=false);}}
  keyForm.addEventListener('submit',event=>{event.preventDefault();keyAction(false);}); $('#check-api-key').addEventListener('click',()=>keyAction(true));
}
const questionMessages=$('#question-messages');
if (questionMessages) {let lastHTML=questionMessages.innerHTML; setInterval(async ()=>{if(document.hidden) return; try {const result=await api(`/api/questions/${questionMessages.dataset.questionId}/messages`,null,'GET'); if(result.html!==lastHTML) {const follow=questionMessages.scrollHeight-questionMessages.scrollTop-questionMessages.clientHeight<100; questionMessages.innerHTML=result.html; lastHTML=result.html; if(follow) questionMessages.scrollTop=questionMessages.scrollHeight;}} catch {}},5000);}
