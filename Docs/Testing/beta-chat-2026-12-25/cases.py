# 만든 문장만 있다. 한 줄: 대화 하나 = [(사용자 말, 검사), ...]. 검사는 (응답, 상태 보는 도구) -> bool
import re
SAVED = r'추가했|옮겼|바꿨|저장했|늘렸|줄였|삭제했|지웠'
BAD = r'이해하지 못했|못 알아|답하지 못|확인되지 않|처리하지 못했|찾지 못|지금 저장할|DB|알려줘\.|알려 줘|어떤 일정이나'
def at(title, day, clock, minutes=None):
    return lambda r, w: any(title in t and d == w.day(day) and c == clock and (minutes is None or m == minutes) for t, d, c, m in w.rows())
def known(r, w):
    if '비' in r['message']: return True
    ok = set()
    for t, d, c, m in w.rows():
        a = int(c[:2]) * 60 + int(c[3:]); ok |= {c, f'{(a + m) // 60 % 24:02d}:{(a + m) % 60:02d}'}
    return all(x in ok for x in re.findall(r'\d{2}:\d{2}', r['message']))
def says(*need): return lambda r, w: all(re.search(n, r['message']) for n in need) and w.same() and not re.search(BAD, r['message']) and known(r, w)
def ask(*need): return lambda r, w: w.same() and all(re.search(n, r['message']) for n in need) and not re.search(BAD, r['message'])
def warm(r, w): return w.same() and not r['buttons'] and not re.search(BAD, r['message']) and len(r['message']) < 160
def cannot(r, w): return w.same() and bool(re.search(r'못\s|못해|못 해|어려워|할 수 없|수 없|지원하지 않', r['message'])) and not re.search(r'이해하지 못|답하지 못|처리하지 못', r['message']) and len(r['message']) < 200
def waiting(title): return lambda r, w: w.same() and r['waiting_for_approval'] and title in r['message']
def quiet(r, w): return w.same() and not r['waiting_for_approval'] and not re.search(r'이해하지 못|DB', r['message'])
def gone(title): return lambda r, w: not any(title in t for t, *_ in w.rows())
def done(title): return lambda r, w: w.done(title)
def both(*c): return lambda r, w: all(f(r, w) for f in c)
def any_(*c): return lambda r, w: any(f(r, w) for f in c)
def due(title, day): return lambda r, w: w.due(title) == w.day(day) or (r['waiting_for_approval'] and title in r['message'] and (w.md(day) in r['message'] or w.day(day) in r['message']))
DEV = [
 [('내일 점심에 친구랑 밥 약속 있어', any_(ask(r'몇 시|언제|시간'), lambda r, w: w.same() and len(r['buttons']) > 1)), ('12시 반', any_(ask(r'얼마나|몇 분|걸'), at('밥', 1, '12:30'))), ('1시간', at('밥', 1, '12:30', 60))],
 [('내일 뭐 있어?', says('팀플', '알바')), ('모레는?', says('운동')), ('그거 11시로 바꿔줘', at('운동', 2, '11:00', 60))],
 [('팀플 몇시야', says(r'14:00|2시')), ('한시간만 미뤄줘', at('팀플', 1, '15:00', 60)), ('아니다 원래대로', both(at('팀플', 1, '14:00', 60), lambda r, w: not w.same()))],
 [('오늘 힘들다', warm), ('ㅠㅠ 시험 망한거같아', warm)],
 [('너 이름이 뭐야?', both(warm, says('하루'))), ('너 뭐 할 수 있어?', says('일정'))],
 [('오늘 날씨 어때', cannot), ('노래 틀어줘', cannot), ('친구한테 카톡 보내줘', cannot)],
 [('월욜에 치과 몇시더라', says(r'15:00|3시')), ('그거 취소됐어', waiting('치과')), ('btn:승인', gone('치과'))],
 [('모레 운동 빼줘', waiting('운동')), ('아냐 냅둬', quiet)],
 [('내일 3시부터 5시까지 도서관에서 공부할래', at('공부', 1, '15:00', 120)), ('아니 4시부터', at('공부', 1, '16:00'))],
 [('방청소 다했어', done('방 청소')), ('고마워', warm)],
 [('내일 아침 9시에 러닝 30분 넣고 일요일 저녁 7시에 엄마랑 통화 20분 넣어줘', both(at('러닝', 1, '09:00', 30), at('통화', 2, '19:00', 20)))],
 [('경제학 레포트 언제까지였지', says(r'29일|화')), ('하루만 미루자', due('경제학 레포트', 5))],
 [('내일 알바 5시로 땡겨줘', at('알바', 1, '17:00', 240)), ('되돌려줘', at('알바', 1, '18:00', 240))],
 [('이따 저녁에 시간 돼?', says(r'비|있|20:00|8시'))],
 [('담주 화욜 오후에 미용실 예약', any_(ask(r'몇 시|언제|시간'), lambda r, w: w.same() and len(r['buttons']) > 1)), ('세시', any_(ask(r'얼마나|걸'), at('미용실', 4, '15:00')))],
 [('낼 알바 몇시에 끝나', says(r'22:00|10시'))],
 [('심심해', warm), ('ㅋㅋㅋㅋ', warm)],
 [('내일 일정 다 지워', lambda r, w: w.same() and r['waiting_for_approval'] and '팀플' in r['message'] and '알바' in r['message']), ('ㄴㄴ', quiet)],
 [('팀플회의 세시로 바꺼줘', at('팀플', 1, '15:00', 60))],
]
HOLD = [
 [('일욜에 운동 몇시야?', says(r'10:00|10시')), ('오후 2시로 옮겨줘', at('운동', 2, '14:00', 60))],
 [('월요일 오전에 은행 가야돼', any_(ask(r'몇 시|언제|시간'), lambda r, w: w.same() and len(r['buttons']) > 1)), ('열시 반', any_(ask(r'얼마나|걸'), at('은행', 3, '10:30')))],
 [('요즘 너무 피곤해', warm), ('응원해줘', warm)],
 [('택시 불러줘', cannot), ('내일 비와?', cannot)],
 [('치과 하루 뒤로 미뤄줄래', at('치과', 4, '15:00', 30)), ('다시 원래대로', at('치과', 3, '15:00', 30))],
 [('팀플 회의 취소', waiting('팀플')), ('아 잘못말했어 취소하지마', quiet)],
 [('내일 알바 끝나고 뭐 있어?', both(quiet, says(r'없|비')))],
 [('레포트 다 썼어!', done('경제학 레포트'))],
 [('오늘 밤 11시에 일기쓰기 20분이랑 내일 오전 10시 빨래 1시간 추가해줘', both(at('일기', 0, '23:00', 20), at('빨래', 1, '10:00', 60)))],
 [('다음주 수요일 두시에 조별과제 모임 한시간 반', at('조별과제', 5, '14:00', 90)), ('아 목요일이었다', at('조별과제', 6, '14:00', 90))],
 [('너 사람이야?', both(warm, says(r'AI|아니'))), ('잘자', warm)],
 [('영어단어 지금 몇분짜리야', says('30분')), ('한시간으로 늘려', at('영어 단어', 0, '20:00', 60))],
 [('내일 뭐있더라', says('팀플', '알바')), ('그중에 알바만 30분 늦게 시작하게 해줘', at('알바', 1, '18:30', 240))],
 [('모레 11시에 카페', any_(ask(r'얼마나|걸'), at('카페', 2, '11:00'))), ('2시간 정도', at('카페', 2, '11:00', 120))],
]

def look(r, w): return True
MORE = [
 [('안녕!', look), ('이번주 토요일에 뭐있어', look), ('그럼 일요일은', look)],
 [('나 다음주에 시험인데 공부 언제 하지', look), ('화요일 저녁에 두시간', look)],
 [('알바 토요일 말고 일요일로 바꿔줘', look), ('아 아니다', look)],
 [('오늘 할거 뭐야', look), ('그거 다했어', look), ('굿', look)],
 [('내일 5시 헬스', look), ('1시간', look), ('장소는 학교 헬스장', look)],
 [('매주 월요일 저녁 7시에 동아리 2시간', look)],
 [('제일 바쁜 날이 언제야?', look), ('다음주에 한가한 날은?', look)],
 [('사진 보여줘', look), ('그럼 뭐 할 수 있는데', look)],
 [('방 청소 내일로 잡아줘', look), ('오전 11시', look)],
 [('팀플 회의 장소 도서관으로 바꿔줘', look), ('운동이랑 치과 지워줘', look), ('응', look)],
 [('치과 시간 바뀌었어', look), ('4시', look)],
 [('너 때문에 늦었잖아', look), ('알람 울려줘', look)],
 [('경제학 레포트 뭐 해야돼?', look), ('레포트 금요일까지로 바꿔줘', look), ('승인', look)],
 [('내일 새벽 2시에 비행기', look), ('엄마 생일 1월 3일이야', look)],
]
