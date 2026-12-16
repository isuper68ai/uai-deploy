import {restaurantNow} from './domain.js';

export async function requestReply(state,dialog,message) {
  const {settings}=state;
  const now=restaurantNow(settings.timezone);
  const menu=state.dishes.filter(dish=>dish.available&&!dish.deleted);
  const bookings=state.bookings.filter(item=>item.status==='confirmed'&&item.end>=now)
    .sort((left,right)=>left.start.localeCompare(right.start));
  const request={
    message:message.text,
    history:dialog.messages.slice(0,dialog.messages.indexOf(message)).filter(entry=>['user','assistant','manager'].includes(entry.role))
      .slice(-8).map(entry=>({role:entry.role,text:entry.text.slice(0,500)})),
    snapshot:{
      name:settings.title,address:settings.address,phone:settings.phone,now,timezone:settings.timezone,
      prompt:settings.prompt.slice(0,500),hours:settings.hours,
      menu:menu.slice(0,30).map(({id,name,ingredients,price})=>({id,name:name.slice(0,90),ingredients:ingredients.slice(0,100),price})),
      menuIncomplete:menu.length>30,
      tables:state.tables.map(({id,capacity})=>({id,capacity})),
      bookings:bookings.slice(0,24).map(({start,end,table,whole})=>({start,end,table,whole})),
      bookingsIncomplete:bookings.length>24,
      services:state.services.slice(0,8).map(({name,description,price})=>({name:name.slice(0,120),description:description.slice(0,150),price:price.slice(0,40)})),
    },
  };
  const encoder=new TextEncoder();
  while (request.history.length&&encoder.encode(JSON.stringify(request)).length>15000) request.history.shift();
  while (request.snapshot.menu.length&&encoder.encode(JSON.stringify(request)).length>15000) {
    request.snapshot.menu.pop();
    request.snapshot.menuIncomplete=true;
  }
  const response=await fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify(request),signal:AbortSignal.timeout(29000)});
  const result=await response.json().catch(()=>null);
  if (!response.ok||typeof result?.text!=='string') throw new Error(result?.error??'AI-чат недоступен. Попробуйте позже.');
  return result;
}
