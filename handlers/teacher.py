import asyncio, logging, calendar
from datetime import datetime,timedelta
from aiogram import Router,F
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State,StatesGroup
from aiogram.types import InlineKeyboardMarkup,InlineKeyboardButton
from config import ADMIN_IDS
from teacher_db import *
router=Router()
router.message.filter(F.from_user.id.in_(ADMIN_IDS),F.chat.type=='private')
router.callback_query.filter(F.from_user.id.in_(ADMIN_IDS),F.message.chat.type=='private')
class Input(StatesGroup): waiting=State()
STATUS={'plan':'⏳ План','done':'✅ Проведено','miss':'❌ Пропущено','cancel':'⚪ Отменено','moved':'🔄 Перенесено'}
def kb(rows): return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=t,callback_data='t:'+v) for t,v in row] for row in rows])
def back(): return [('◀ Кабинет','menu')]
# One active teacher screen per private chat. Notifications remain separate.
_screens = {}

async def safe_delete(m, message_id):
    try:
        await m.bot.delete_message(chat_id=m.chat.id, message_id=message_id)
    except (TelegramBadRequest, TelegramForbiddenError):
        logging.debug('Could not delete message %s', message_id)

async def show(m, text, rows):
    chat_id = m.chat.id
    markup = kb(rows + [back()])
    previous = _screens.get(chat_id)
    # Callback messages are bot messages; text input comes from the admin.
    target = m.message_id if m.from_user and m.from_user.is_bot else previous
    if target is not None:
        try:
            await m.bot.edit_message_text(chat_id=chat_id, message_id=target,
                                          text=text, reply_markup=markup)
        except TelegramBadRequest as exc:
            if 'message is not modified' not in str(exc).lower():
                if not any(x in str(exc).lower() for x in (
                    'message to edit not found', "message can't be edited", 'there is no text in the message to edit')):
                    raise
                target = None
        except TelegramForbiddenError:
            target = None
    if target is None:
        sent = await m.answer(text, reply_markup=markup)
        target = sent.message_id
    _screens[chat_id] = target
    if previous is not None and previous != target:
        await safe_delete(m, previous)

async def menu(m): await show(m,'Кабинет преподавателя',[ [('Ученики','students'),('Расписание','day')],[('Неделя','week'),('Месяц','month')],[('Отчёты','reports'),('Часовой пояс','tz')],[('Незаполненные занятия','pending')]])
@router.message(Command('teacher'))
async def command(m,state):
    await state.clear(); await menu(m); await safe_delete(m,m.message_id)
async def ask(m,state,action,ident,prompt):
    await state.set_state(Input.waiting); await state.set_data({'action':action,'id':ident,'prompt':prompt}); await show(m,prompt,[])
async def student(uid,i):
    r=await query('SELECT * FROM t_students WHERE owner=? AND id=?',(uid,i)); return r[0] if r else None
async def lesson(uid,i):
    r=await query('SELECT l.*,s.name FROM t_lessons l JOIN t_students s ON s.id=l.student WHERE s.owner=? AND l.id=?',(uid,i)); return r[0] if r else None
async def card(m,uid,i):
    s=await student(uid,i)
    if not s: return
    rules=await query('SELECT * FROM t_rules WHERE student=? AND until IS NULL',(i,)); days=['Пн','Вт','Ср','Чт','Пт','Сб','Вс']
    await show(m,f"{s['name']} • {s['rate']} ₽ / {s['duration']} мин\n"+('Активен' if s['active'] else 'Архив')+'\n'+ '\n'.join(f"{days[r['weekday']]} {r['clock']} МСК" for r in rules),[[('Редактировать',f'edit:{i}'),('Архив / вернуть',f'archive:{i}')],[('Постоянное время',f'rule:{i}'),('Разовое занятие',f'once:{i}')]]+[[('Удалить правило '+days[r['weekday']]+' '+r['clock'],f'delrule:{r["id"]}')] for r in rules]+[[('История',f'history:{i}')]])
async def lesson_card(m,uid,i):
    l=await lesson(uid,i)
    if not l:return
    tz=await tz_for(uid); dt=local(l['start'],tz)
    await show(m,f"{l['name']} • {dt:%d.%m %H:%M} ({local(l['start'],MSK):%H:%M} МСК)\n{STATUS[l['status']]}\nТема: {l['topic'] or '—'}\nКомментарий: {l['note'] or '—'}\nСтавка: {l['rate']} ₽; начислено: {l['charge']} ₽; оплачено: {l['paid']} ₽",[[('Проведено',f'done:{i}'),('Пропущено',f'miss:{i}')],[('Перенести',f'move:{i}'),('Отменить',f'cancel:{i}')],[('Тема / комментарий',f'topic:{i}'),('Начисление / оплата',f'pay:{i}')]])
async def listing(m,uid,rs,title,page=0,route='day'):
    page=max(0,page); chunk=rs[page*15:page*15+15]; tz=await tz_for(uid)
    rows=[[(f"{local(l['start'],tz):%d.%m %H:%M} {l['name'][:28]} {STATUS[l['status']]}",f'l:{l["id"]}')] for l in chunk]
    nav=[]
    if page:nav.append(('◀',f'{route}:{page-1}'))
    if len(rs)>(page+1)*15:nav.append(('▶',f'{route}:{page+1}'))
    if nav:rows.append(nav)
    await show(m,title+f' • UTC{tz.utcoffset(None).total_seconds()/3600:+g}\nВсего: {len(rs)}',rows)
def bounds(now,kind):
    a=now.replace(hour=0,minute=0,second=0,microsecond=0)
    if kind=='week':a-=timedelta(days=a.weekday()); b=a+timedelta(days=7)
    elif kind=='month':a=a.replace(day=1); b=a+timedelta(days=calendar.monthrange(a.year,a.month)[1])
    elif kind=='year':a=a.replace(month=1,day=1); b=a.replace(year=a.year+1)
    else:b=a+timedelta(days=1)
    return a,b
async def report(m,uid,a,b):
    rs=await lessons(uid,a,b); lines=[f'Отчёт {a:%d.%m.%Y} — {b-timedelta(days=1):%d.%m.%Y}']
    lines += [f'{v}: {sum(l["status"]==k for l in rs)}' for k,v in STATUS.items()]
    c=sum(l['charge'] for l in rs); p=sum(l['paid'] for l in rs)
    lines += [f'План (не завершено): {sum(l["rate"] for l in rs if l["status"] in ("plan","moved"))} ₽',f'Начислено: {c} ₽',f'Оплачено по занятиям периода: {p} ₽',f'Долг: {sum(max(0,l["charge"]-l["paid"]) for l in rs)} ₽']
    await show(m,'\n'.join(lines),[])
@router.callback_query(F.data.startswith('t:'))
async def callback(c,state):
    await c.answer(); await state.clear(); uid=c.from_user.id; m=c.message; parts=c.data.split(':'); action=parts[1]; i=int(parts[2]) if len(parts)>2 else 0
    tz=await tz_for(uid); now=datetime.now(tz)
    if action=='menu':await menu(m)
    elif action=='students':
        rs=await query('SELECT * FROM t_students WHERE owner=? ORDER BY active DESC,name',(uid,)); await show(m,'Ученики',[[('Добавить','add')]]+ [[(s['name'][:45]+(' (архив)' if not s['active'] else ''),f's:{s["id"]}')] for s in rs[i*20:i*20+20]]+([[('Следующие',f'students:{i+1}')]] if len(rs)>(i+1)*20 else [])+([[('Предыдущие',f'students:{i-1}')]] if i else []))
    elif action=='add':await ask(m,state,action,0,'Имя; ставка в рублях; длительность в минутах\nНапример: Иван; 2000; 60')
    elif action=='s':await card(m,uid,i)
    elif action in ('edit','rule','once') and await student(uid,i):
        await ask(m,state,action,i,{'edit':'Имя; ставка; длительность','rule':'День недели (1=Пн, 7=Вс); ЧЧ:ММ (местное время)','once':'Дата и время (местное): ГГГГ-ММ-ДД ЧЧ:ММ'}[action])
    elif action in ('archive','delrule'):
        if action=='archive':
            s=await student(uid,i)
            if not s:return
            if not s['active']:
                await query('UPDATE t_students SET active=1 WHERE id=?',(i,),True); return await card(m,uid,i)
            rules=await query('SELECT id FROM t_rules WHERE student=? AND until IS NULL',(i,)); await query('UPDATE t_students SET active=0 WHERE id=?',(i,),True)
            await query("UPDATE t_lessons SET status='cancel' WHERE student=? AND start>=? AND status IN ('plan','moved')",(i,stamp(now)),True)
        else:rules=await query('SELECT r.id FROM t_rules r JOIN t_students s ON s.id=r.student WHERE s.owner=? AND r.id=?',(uid,i))
        for r in rules:
            await query('UPDATE t_rules SET until=? WHERE id=?',((datetime.now(MSK).date()-timedelta(days=1)).isoformat(),r['id']),True)
            await query("UPDATE t_lessons SET status='cancel' WHERE rule=? AND start>=? AND status IN ('plan','moved')",(r['id'],stamp(now)),True)
        await show(m,'Готово. История сохранена.',[])
    elif action in ('day','week','month','pending','history'):
        if action=='pending':
            await generate(uid,now.astimezone(MSK).date()); rs=await query("SELECT l.*,s.name FROM t_lessons l JOIN t_students s ON s.id=l.student WHERE s.owner=? AND l.status IN ('plan','moved') AND datetime(l.start,'+'||l.duration||' minutes')<=datetime(?) ORDER BY l.start",(uid,stamp(now)))
        elif action=='history':rs=await query('SELECT l.*,s.name FROM t_lessons l JOIN t_students s ON s.id=l.student WHERE s.owner=? AND s.id=? ORDER BY l.start DESC',(uid,i))
        else:rs=await lessons(uid,*bounds(now,action))
        await listing(m,uid,rs,action if action=='history' else {'day':'Сегодня','week':'Неделя','month':'Месяц','pending':'Незаполненные'}[action],(int(parts[3]) if len(parts)>3 else 0) if action=='history' else i,action if action!='history' else 'history:'+str(i))
    elif action=='l':await lesson_card(m,uid,i)
    elif action in ('done','miss','cancel','move','topic','pay') and (l:=await lesson(uid,i)):
        if action=='done':await query("UPDATE t_lessons SET status='done',charge=rate WHERE id=?",(i,),True); await ask(m,state,'topic',i,'Тема; комментарий (можно оставить пустым после ; )')
        elif action=='miss':await ask(m,state,action,i,'Сколько начислить за пропуск? 0 — бесплатно.')
        elif action=='cancel':await query("UPDATE t_lessons SET status='cancel',charge=0 WHERE id=?",(i,),True); await lesson_card(m,uid,i)
        else:await ask(m,state,action,i,{'move':'Новая дата и время: ГГГГ-ММ-ДД ЧЧ:ММ','topic':'Тема; комментарий','pay':'Начислено; оплачено (рубли, итоговые суммы)'}[action])
    elif action=='tz':await show(m,'Выбери часовой пояс. Расписание не сдвигается.',[[ (f'UTC{z:+d} / МСК{z-3:+d}',f'zone:{z}') for z in range(a,min(a+3,15))] for a in range(-12,15,3)])
    elif action=='zone':
        if -12<=i<=14:await query('INSERT INTO t_settings(owner,offset) VALUES(?,?) ON CONFLICT(owner) DO UPDATE SET offset=excluded.offset',(uid,i),True)
        await menu(m)
    elif action=='reports':await show(m,'Отчёты',[[('Неделя','rw'),('Месяц','rm'),('Год','ry')],[('Произвольный период','custom')]])
    elif action in ('rw','rm','ry'):await report(m,uid,*bounds(now,{'rw':'week','rm':'month','ry':'year'}[action]))
    elif action=='custom':await ask(m,state,action,0,'Начало; конец (включительно), ГГГГ-ММ-ДД; ГГГГ-ММ-ДД')
@router.message(Input.waiting,F.text,~F.text.startswith("/"))
async def receive(m,state):
    if m.text.startswith('/'): await state.clear(); return await menu(m)
    uid=m.from_user.id; data=await state.get_data(); action=data['action']; i=data['id']; tz=await tz_for(uid); now=datetime.now(tz); text=m.text.strip()
    try:
        if action in ('add','edit'):
            name,rate,duration=map(str.strip,text.split(';')); rate=int(rate); duration=int(duration)
            if not name or len(name)>100 or not 0<=rate<=10000000 or not 1<=duration<=720:raise ValueError()
            if action=='add':i=await query('INSERT INTO t_students(owner,name,rate,duration) VALUES(?,?,?,?)',(uid,name,rate,duration),True)
            elif await student(uid,i):
                await query('UPDATE t_students SET name=?,rate=?,duration=? WHERE id=?',(name,rate,duration,i),True)
                await query("UPDATE t_lessons SET rate=?,duration=? WHERE student=? AND start>=? AND status='plan' AND charge=0 AND paid=0",(rate,duration,i,stamp(now)),True)
            await state.clear(); return await card(m,uid,i)
        elif action in ('rule','once'):
            s=await student(uid,i)
            if not s or not s['active']:raise ValueError('Ученик в архиве')
            if action=='rule':
                day,clock=map(str.strip,text.split(';')); day=int(day)-1; t=datetime.strptime(clock,'%H:%M').time()
                if not 0<=day<=6:raise ValueError()
                dt=datetime.combine(now.date()+timedelta(days=(day-now.weekday())%7),t,tz)
                if dt<now:dt+=timedelta(days=7)
                ms=dt.astimezone(MSK)
                for n in range(8):
                    if await conflict(uid,stamp(dt+timedelta(weeks=n)),s['duration']):raise ValueError('Пересечение в ближайшие 8 недель')
                await query('INSERT INTO t_rules(student,weekday,clock,since) VALUES(?,?,?,?)',(i,ms.weekday(),ms.strftime('%H:%M'),ms.date().isoformat()),True)
            else:
                dt=datetime.strptime(text,'%Y-%m-%d %H:%M').replace(tzinfo=tz); start=stamp(dt)
                if await conflict(uid,start,s['duration']):raise ValueError('Время занято')
                await query('INSERT INTO t_lessons(student,start,duration,rate) VALUES(?,?,?,?)',(i,start,s['duration'],s['rate']),True)
            await state.clear(); return await card(m,uid,i)
        elif action=='custom':
            a,b=[datetime.strptime(x.strip(),'%Y-%m-%d').replace(tzinfo=tz) for x in text.split(';')]; b+=timedelta(days=1)
            if not a<b or (b-a).days>3660:raise ValueError()
            await state.clear(); return await report(m,uid,a,b)
        else:
            l=await lesson(uid,i)
            if not l:raise ValueError()
            if action=='topic':
                topic,_,note=text.partition(';'); await query('UPDATE t_lessons SET topic=?,note=? WHERE id=?',(topic.strip()[:500],note.strip()[:500],i),True)
            elif action=='miss':
                amount=int(text)
                if not 0<=amount<=10000000:raise ValueError()
                await query("UPDATE t_lessons SET status='miss',charge=? WHERE id=?",(amount,i),True)
            elif action=='pay':
                charge,paid=map(int,text.split(';'))
                if not 0<=charge<=10000000 or not 0<=paid<=10000000:raise ValueError()
                await query('UPDATE t_lessons SET charge=?,paid=? WHERE id=?',(charge,paid,i),True)
            elif action=='move':
                if l['status'] in ('done','miss') or l['paid'] or l['charge']:raise ValueError('Сначала обнули начисление и оплату; завершённые уроки не переносятся')
                dt=datetime.strptime(text,'%Y-%m-%d %H:%M').replace(tzinfo=tz); start=stamp(dt)
                if await conflict(uid,start,l['duration'],i):raise ValueError('Время занято')
                await query("UPDATE t_lessons SET start=?,status='moved',notified=0 WHERE id=?",(start,i),True)
            await state.clear(); return await lesson_card(m,uid,i)
    except ValueError as e:
        await show(m, data.get('prompt','Введи данные повторно.')+'\n\nПроверь формат и значения. '+str(e), [])
    finally:
        await safe_delete(m,m.message_id)
async def reminders(bot):
    while True:
        for uid in ADMIN_IDS:
            try:
                tz=await tz_for(uid); now=datetime.now(tz); await generate(uid,now.astimezone(MSK).date())
                rs=await query("SELECT l.*,s.name FROM t_lessons l JOIN t_students s ON s.id=l.student WHERE s.owner=? AND l.status IN ('plan','moved') AND l.notified=0 AND datetime(l.start,'+'||l.duration||' minutes')<=datetime(?) ORDER BY l.start LIMIT 10",(uid,stamp(now)))
                for l in rs:
                    await bot.send_message(uid,f"Заполни отчёт: {l['name']} • {local(l['start'],tz):%d.%m %H:%M}",reply_markup=kb([[('Открыть занятие',f'l:{l["id"]}')]])); await query('UPDATE t_lessons SET notified=1 WHERE id=?',(l['id'],),True)
                if now.hour>=8:
                    r=await query('SELECT morning FROM t_settings WHERE owner=?',(uid,)); today=now.date().isoformat()
                    if not r or r[0][0]!=today:
                        rs=await lessons(uid,*bounds(now,'day')); lines=[f"{local(l['start'],tz):%H:%M} {l['name']}" for l in rs if l['status'] in ('plan','moved')]
                        await bot.send_message(uid,('Расписание на сегодня:\n'+'\n'.join(lines) if lines else 'Сегодня нет запланированных занятий.')[:4000]); await query('INSERT INTO t_settings(owner,morning) VALUES(?,?) ON CONFLICT(owner) DO UPDATE SET morning=excluded.morning',(uid,today),True)
            except Exception:logging.exception('Teacher reminders: %s',uid)
        await asyncio.sleep(60)
