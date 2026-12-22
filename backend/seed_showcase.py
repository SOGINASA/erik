"""Витринное наполнение платформы для презентации (вызывается из seed.seed_demo).

Базовый сид (seed.py) поднимает ядро: PARK18, пять НКО, историю координатора в
Петропавловске. Здесь — всё, чтобы каждый экран выглядел как живая платформа:

  • ещё 7 НКО с контактами, фото и координаторами;
  • пул из 90 волонтёров с интересами и «характером» (латентная надёжность);
  • прошедшие сборы по всей стране, закрытые тем же finalize_gathering, что и в проде:
    журнал явки, часы, надёжность, бейджи, бэктест прогноза — настоящие;
  • ~45 будущих мероприятий с обложками, ролями и реальными ростерами (прогноз явки
    считается по людям, а не по going_cache);
  • 15 ведущих вузов: описание, обложка, координатор, участники, заявки со студбилетами
    и мероприятия сообщества;
  • демо-волонтёр Аружан (кнопка «Волонтёр» на странице входа) с историей, записями,
    членством в AITU, подписками, диалогами и уведомлениями;
  • очереди модерации: сборы на проверке, заявки НКО, заявки на роль, жалобы;
  • заявки волонтёров в штаб организатора, отзывы и подписки на НКО.

Всё детерминировано (фиксированное зерно) и идемпотентно: повторный запуск видит
маркер SHOW-MARK и ничего не дублирует.
"""
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

from models import (
    db, User, Gathering, GatheringCoordinator, GatheringRole, Participant, Application,
    Org, Follow, OrgReview, Notification, Conversation, ConversationMember, Message,
    Report, RoleRequest, OrgApplication, University, UniversityMembership,
)

MARKER = 'SHOWMK'
RND_SEED = 20261221

# Сколько обложек лежит в front/public/assets/covers на каждую тему:
# <тема>.jpg, <тема>-2.jpg … <тема>-N.jpg. Сид выбирает вариант по коду события.
COVERS = '/assets/covers'
COVER_COUNTS = {
    'eco': 7, 'elderly': 6, 'animals': 5, 'blood': 4, 'edu': 5, 'trees': 6,
    'homeless': 4, 'medical': 6, 'disaster': 4, 'sport': 6, 'culture': 8, 'it': 6,
}
UNI_COVERS = '/assets/universities'
# Официальные логотипы с сайтов вузов, сведённые в квадратные плитки 256x256.
UNI_LOGOS = '/assets/universities/logos'
DEMO_ASSETS = Path(__file__).with_name('demo_assets')


def cover(theme, n):
    count = COVER_COUNTS.get(theme, 1)
    k = n % count
    return f'{COVERS}/{theme}.jpg' if k == 0 else f'{COVERS}/{theme}-{k + 1}.jpg'


def _now():
    return datetime.now(timezone.utc)


def _at(days, hh=10, mm=0):
    d = _now() + timedelta(days=days)
    return d.replace(hour=hh, minute=mm, second=0, microsecond=0)


def _naive(dt):
    return dt.replace(tzinfo=None) if dt.tzinfo else dt


def _user(device_id, **fields):
    from seed import _demo_user
    return _demo_user(device_id, **fields)


# ─────────────────────────────────────────────────────────────────────────────
#  Справочные данные
# ─────────────────────────────────────────────────────────────────────────────

CITY_RU = {'ast': 'Астана', 'alm': 'Алматы', 'shy': 'Шымкент', 'kar': 'Караганда',
           'pet': 'Петропавловск', 'akt': 'Актобе', 'pav': 'Павлодар', 'tar': 'Тараз',
           'ukk': 'Усть-Каменогорск'}

# (id, name, cat, city, verified, about_ru, about_kz)
NEW_ORGS = [
    (6, 'Жасыл Ел Астана', 'trees', 'ast', True,
     'Высаживаем деревья и ухаживаем за скверами столицы. За три сезона — 4 200 саженцев.',
     'Елорда скверлерінде ағаш отырғызамыз. Үш маусымда — 4 200 көшет.'),
    (7, 'Qamqor', 'homeless', 'alm', True,
     'Горячие обеды, пункт обогрева и консультации для людей без дома. Работаем круглый год.',
     'Баспанасыз жандарға ыстық тамақ, жылыну пункті және кеңес. Жыл бойы жұмыс істейміз.'),
    (8, 'Мейірім', 'medical', 'kar', True,
     'Волонтёры в больницах: сопровождение пациентов, досуг в детских отделениях, курсы первой помощи.',
     'Ауруханадағы еріктілер: науқастарды алып жүру, балалар бөлімінде бос уақыт, алғашқы көмек курстары.'),
    (9, 'Волонтёрский спасотряд «Сенім»', 'disaster', 'pav', True,
     'Помощь при паводках и ЧС: мешки с песком, эвакуация, пункты временного размещения.',
     'Су тасқыны мен ТЖ кезінде көмек: құм қаптары, эвакуация, уақытша орналастыру пункттері.'),
    (10, 'Код будущего', 'it', 'ast', True,
     'Студенты-айтишники учат пожилых и школьников цифровой грамотности.',
     'IT-студенттер қарттар мен оқушыларға цифрлық сауаттылықты үйретеді.'),
    (11, 'Бегущие сердца', 'sport', 'alm', True,
     'Волонтёры на городских забегах и крупных спортивных стартах.',
     'Қалалық жүгірістер мен ірі спорттық жарыстардағы еріктілер.'),
    (12, 'Кітап әлемі', 'culture', 'shy', False,
     'Книжные фестивали, читательские клубы и библиотеки во дворах Шымкента.',
     'Шымкенттегі кітап фестивальдері, оқырмандар клубы және аула кітапханалары.'),
]

ORG_EXTRA = {
    1: ('ул. Конституции 15, офис 3', '@chistyi_dvor', '+7 715 250 11 22', ['eco', 'trees']),
    2: ('пр. Республики 24', '@serebro_ast', '+7 717 255 40 01', ['elderly']),
    3: ('Наурызбайский р-н, ул. Шугыла 7', '@lapa_pomoshi', '+7 727 390 12 12', ['animals']),
    4: ('пр. Бухар-жырау 12', '@krov_geroev', '+7 721 241 05 05', ['blood', 'medical']),
    5: ('ул. Тауке хана 101', '@deti_budushego', '+7 725 253 77 10', ['edu']),
    6: ('пр. Кабанбай батыра 53', '@zhasyl_el_ast', '+7 717 270 30 30', ['trees', 'eco']),
    7: ('ул. Жибек жолы 50', '@qamqor_kz', '+7 727 330 21 00', ['homeless', 'elderly']),
    8: ('ул. Ерубаева 41', '@meyirim_krg', '+7 721 250 60 60', ['medical']),
    9: ('ул. Торайгырова 64', '@senim_rescue', '+7 718 255 19 19', ['disaster']),
    10: ('пр. Мангилик Ел 55/11, C1', '@kod_budushego', '+7 717 264 64 64', ['it', 'edu']),
    11: ('ул. Абая 48, спорткомплекс', '@running_hearts', '+7 727 222 42 42', ['sport']),
    12: ('ул. Байтурсынова 9', '@kitap_alemi', '+7 725 240 08 08', ['culture']),
}

ORG_COORDS = ['Мадина Касымова', 'Ержан Абенов', 'Ольга Лим', 'Айбек Нургалиев', 'Сабина Ермекова',
              'Кирилл Петров', 'Жанар Утебаева', 'Нурлан Сейткали']

FIRST = ['Аружан', 'Айгерим', 'Нурсултан', 'Алихан', 'Дана', 'Мадина', 'Ернар', 'Асель', 'Тамерлан',
         'Камила', 'Диас', 'Айым', 'Арсен', 'Жансая', 'Бекзат', 'Томирис', 'Санжар', 'Алина',
         'Ислам', 'Дильназ', 'Максим', 'Анастасия', 'Илья', 'Полина', 'Артём', 'София', 'Даниил',
         'Виктория', 'Руслан', 'Карина', 'Олжас', 'Меруерт', 'Абылай', 'Жанель', 'Темирлан', 'Ажар']
LAST = ['Ахметова', 'Сейткали', 'Нурланов', 'Ким', 'Жумабаева', 'Оспанов', 'Ли', 'Тулегенова',
        'Абдрахманов', 'Есенова', 'Иванов', 'Пак', 'Мукашева', 'Бекенов', 'Смагулова', 'Кенжебаев',
        'Цой', 'Садыкова', 'Ержанов', 'Алиева']

SKILL_TEXT = ['Организация', 'Первая помощь', 'Водитель кат. B', 'Фото', 'Работа с детьми',
              'Английский язык', 'SMM', 'Готовка']
APP_SKILLS = ['org', 'firstAid', 'driver', 'photo', 'heavy', 'kids', 'cook', 'media']

# Роли на сборах по темам: (ru, kz, capacity, newbie)
THEME_ROLES = {
    'eco': [('Раздача мешков и перчаток', 'Қап пен қолғап тарату', 4, True),
            ('Сортировка мусора', 'Қоқысты сұрыптау', 10, True), ('Фотограф', 'Фотограф', 1, False)],
    'trees': [('Копка лунок', 'Шұңқыр қазу', 12, True), ('Полив саженцев', 'Көшеттерді суару', 6, True),
              ('Инструктаж по посадке', 'Отырғызу нұсқаулығы', 2, False)],
    'elderly': [('Доставка продуктов', 'Азық-түлік жеткізу', 6, True), ('Беседа и чаепитие', 'Әңгіме және шай', 8, True),
                ('Водитель', 'Жүргізуші', 2, False)],
    'animals': [('Выгул собак', 'Иттерді серуендету', 8, True), ('Уборка вольеров', 'Вольерлерді тазалау', 6, True),
                ('Фото для пристроя', 'Үй табуға фото', 1, False)],
    'blood': [('Регистрация доноров', 'Донорларды тіркеу', 3, True), ('Чай и печенье после сдачи', 'Тапсырудан кейін шай', 2, True)],
    'edu': [('Наставник по математике', 'Математика тәлімгері', 4, False), ('Чтение с младшими', 'Кішілермен оқу', 6, True)],
    'homeless': [('Раздача горячих обедов', 'Ыстық тамақ тарату', 8, True), ('Помощь на кухне', 'Асханада көмек', 6, True),
                 ('Водитель', 'Жүргізуші', 2, False)],
    'medical': [('Сопровождение пациентов', 'Науқастарды алып жүру', 6, False), ('Аниматор в детском отделении', 'Балалар бөліміндегі аниматор', 3, True)],
    'disaster': [('Мешки с песком', 'Құм қаптары', 20, True), ('Пункт выдачи', 'Беру пункті', 6, True), ('Водитель', 'Жүргізуші', 3, False)],
    'sport': [('Пункт воды', 'Су пункті', 10, True), ('Регистрация участников', 'Қатысушыларды тіркеу', 6, True), ('Медпост', 'Медпост', 2, False)],
    'culture': [('Встреча гостей', 'Қонақтарды қарсы алу', 6, True), ('Детская зона', 'Балалар аймағы', 4, True)],
    'it': [('Наставник за ноутбуком', 'Ноутбук тәлімгері', 8, True), ('Помощь со смартфонами', 'Смартфонмен көмек', 6, True)],
}

# Будущие мероприятия НКО и координаторов:
# (код, org_id|None, город, тема, ru, kz, место ru, место kz, через дней, час, формат, нужно)
UPCOMING = [
    ('ESL01', 1, 'ast', 'eco', 'Уборка набережной Есиля', 'Есіл жағалауын тазалау', 'Набережная у моста Арнау', 'Арнау көпірі жанындағы жағалау', 2, 10, 'one', 30),
    ('BTN02', 1, 'pet', 'eco', 'Чистый двор: Береке', 'Таза аула: Береке', 'Двор ул. Береке 52', 'Береке к. 52 аулысы', 5, 11, 'one', 15),
    ('PLS03', 1, 'ast', 'eco', 'Раздельный сбор в ЖК «Хайвил»', '«Хайвил» ТК-де бөлек жинау', 'ЖК «Хайвил», двор', '«Хайвил» ТК аулысы', 9, 12, 'reg', 10),
    ('KOK04', 11, 'alm', 'eco', 'Уборка тропы на Кок-Жайляу', 'Көк-Жайлау соқпағын тазалау', 'Старт у остановки «Кок-Жайляу»', '«Көк-Жайлау» аялдамасы', 6, 9, 'one', 25),
    ('SRY05', 6, 'ast', 'trees', 'Посадка аллеи в Парке Влюблённых', 'Ғашықтар саябағында аллея отырғызу', 'Парк Влюблённых, южный вход', 'Ғашықтар саябағы, оңтүстік кіреберіс', 4, 10, 'one', 40),
    ('SRY06', 6, 'ast', 'trees', 'Уход за саженцами в Ботаническом саду', 'Ботаника бағында көшет күту', 'Ботанический сад, ворота №2', 'Ботаника бағы, №2 қақпа', 11, 10, 'reg', 15),
    ('KRG07', None, 'kar', 'trees', 'Озеленение школьного двора', 'Мектеп ауласын көгалдандыру', 'Школа-гимназия №38', '№38 мектеп-гимназия', 7, 11, 'one', 20),
    ('ELD08', 2, 'ast', 'elderly', 'Новогодние поздравления в доме престарелых', 'Қарттар үйінде жаңа жыл құттықтауы', 'Дом ветеранов, ул. Кенесары 40', 'Ардагерлер үйі, Кенесары к. 40', 8, 15, 'one', 20),
    ('ELD09', 2, 'ast', 'elderly', 'Продукты для одиноких пенсионеров', 'Жалғыз зейнеткерлерге азық-түлік', 'Склад фонда, пр. Республики 24', 'Қор қоймасы, Республика д. 24', 3, 11, 'reg', 12),
    ('ELD10', 7, 'alm', 'elderly', 'Чай с ветеранами', 'Ардагерлермен шай', 'Центр активного долголетия', 'Белсенді ұзақ өмір орталығы', 6, 14, 'one', 10),
    ('ELD11', None, 'pav', 'elderly', 'Уборка снега у домов пожилых', 'Қарттар үйлерінің қарын тазалау', 'Сбор у ДК «Нефтехимик»', '«Мұнайхимик» МҮ жанында', 4, 9, 'one', 15),
    ('PAW12', 3, 'alm', 'animals', 'Субботник в приюте «Лапа»', '«Лапа» баспанасында сенбілік', 'Приют «Лапа», Наурызбайский р-н', '«Лапа» баспанасы', 3, 10, 'one', 18),
    ('PAW13', 3, 'alm', 'animals', 'Выставка-пристрой «Найди друга»', '«Дос тап» көрмесі', 'ТРЦ «Мега», 1 этаж', '«Мега» СОО, 1 қабат', 10, 12, 'one', 12),
    ('PAW14', None, 'ast', 'animals', 'Утепление будок перед морозами', 'Аяз алдында күшік үйлерін жылыту', 'Муниципальный приют, ул. Шокана 2', 'Муниципалдық баспана, Шоқан к. 2', 5, 11, 'one', 14),
    ('PAW15', 3, 'kar', 'animals', 'Выгул собак в приюте «Дружок»', '«Дружок» баспанасында ит серуендету', 'Приют «Дружок», Майкудук', '«Дружок» баспанасы, Майқұдық', 12, 10, 'reg', 10),
    ('BLD16', 4, 'kar', 'blood', 'Студенческий день донора', 'Студенттік донор күні', 'Центр крови, пр. Бухар-жырау 12', 'Қан орталығы, Бұқар жырау д. 12', 6, 9, 'one', 40),
    ('BLD17', 4, 'ast', 'blood', 'Донорская суббота', 'Донорлық сенбі', 'Научно-производственный центр трансфузиологии', 'Трансфузиология орталығы', 13, 9, 'one', 30),
    ('EDU18', 5, 'shy', 'edu', 'Подготовка к ЕНТ для сельских школьников', 'Ауыл оқушыларын ҰБТ-ға дайындау', 'Школа №12, кабинет 3', '№12 мектеп, 3 кабинет', 4, 15, 'reg', 10),
    ('EDU19', 5, 'shy', 'edu', 'Читаем вместе: клуб для младших', 'Бірге оқимыз: кішілерге клуб', 'Городская детская библиотека', 'Қалалық балалар кітапханасы', 7, 16, 'reg', 8),
    ('EDU20', None, 'akt', 'edu', 'Английский разговорный клуб для подростков', 'Жасөспірімдерге ағылшын клубы', 'Молодёжный центр, ул. Абилкайыр хана 40', 'Жастар орталығы', 5, 17, 'reg', 8),
    ('HML21', 7, 'alm', 'homeless', 'Горячие обеды у вокзала Алматы-2', 'Алматы-2 вокзалында ыстық тамақ', 'Площадь у вокзала Алматы-2', 'Алматы-2 вокзалы алаңы', 2, 18, 'one', 15),
    ('HML22', 7, 'alm', 'homeless', 'Вечер в пункте обогрева', 'Жылыну пунктіндегі кеш', 'Пункт обогрева, ул. Жибек жолы 50', 'Жылыну пункті, Жібек жолы к. 50', 5, 12, 'reg', 10),
    ('HML23', None, 'ast', 'homeless', 'Тёплые наборы для ночлежки', 'Түнеу орнына жылы жиынтықтар', 'Центр адаптации, ул. Ташенова 14', 'Бейімдеу орталығы', 9, 14, 'one', 12),
    ('MED24', 8, 'kar', 'medical', 'Праздник в детском онкоотделении', 'Балалар онкобөлімінде мереке', 'Областная детская больница', 'Облыстық балалар ауруханасы', 8, 14, 'one', 10),
    ('MED25', 8, 'kar', 'medical', 'Курс первой помощи для волонтёров', 'Еріктілерге алғашқы көмек курсы', 'Учебный центр «Мейірім»', '«Мейірім» оқу орталығы', 3, 11, 'reg', 20),
    ('MED26', None, 'alm', 'medical', 'Сопровождение пожилых к врачу', 'Қарттарды дәрігерге алып бару', 'Поликлиника №4', '№4 емхана', 6, 9, 'reg', 8),
    ('DSR27', 9, 'pav', 'disaster', 'Учения: мешки с песком на берегу Иртыша', 'Жаттығу: Ертіс жағасында құм қаптары', 'Набережная Иртыша, лодочная станция', 'Ертіс жағалауы', 10, 9, 'one', 40),
    ('DSR28', 9, 'ukk', 'disaster', 'Дежурство в пункте временного размещения', 'Уақытша орналастыру пунктінде кезекшілік', 'Штаб, ул. Кирова 61', 'Штаб, Киров к. 61', 4, 10, 'reg', 15),
    ('SPT29', 11, 'alm', 'sport', 'Волонтёры зимнего забега Almaty Run', 'Almaty Run қысқы жүгірісінің еріктілері', 'Старт на площади Республики', 'Республика алаңындағы старт', 12, 8, 'one', 50),
    ('SPT30', 11, 'alm', 'sport', 'Инклюзивные «Весёлые старты»', 'Инклюзивті «Көңілді старттар»', 'Спорткомплекс «Балуан Шолак»', '«Балуан Шолақ» спорт кешені', 7, 11, 'one', 20),
    ('SPT31', None, 'ast', 'sport', 'Лыжня здоровья для всей семьи', 'Бүкіл отбасыға денсаулық шаңғысы', 'Центральный парк, лыжная база', 'Орталық саябақ, шаңғы базасы', 14, 10, 'one', 25),
    ('CUL32', 12, 'shy', 'culture', 'Книжный фестиваль «Кітап көктемі»', '«Кітап көктемі» кітап фестивалі', 'Парк Независимости, главная сцена', 'Тәуелсіздік саябағы, басты сахна', 9, 12, 'one', 20),
    ('CUL33', 12, 'shy', 'culture', 'Обмен книгами во дворах', 'Аулаларда кітап алмасу', 'Двор ул. Байтурсынова 9', 'Байтұрсынов к. 9 аулысы', 4, 16, 'one', 8),
    ('CUL34', None, 'tar', 'culture', 'Волонтёры городского Наурыз-фестиваля', 'Қалалық Наурыз фестивалінің еріктілері', 'Площадь Достар', 'Достар алаңы', 15, 11, 'one', 30),
    ('ITD35', 10, 'ast', 'it', 'Смартфон без страха: курс для пенсионеров', 'Қорқынышсыз смартфон: зейнеткерлерге курс', 'Библиотека им. Жумабаева', 'Жұмабаев атындағы кітапхана', 3, 15, 'reg', 12),
    ('ITD36', 10, 'ast', 'it', 'eGov за час: помогаем получить справки онлайн', 'eGov бір сағатта: анықтаманы онлайн алу', 'ЦОН района Есиль, зал ожидания', 'Есіл ауданы ХҚКО', 6, 11, 'one', 10),
    ('ITD37', None, 'kar', 'it', 'Хакатон для НКО: сайт за выходные', 'ҮЕҰ хакатоны: демалыста сайт', 'IT-хаб Караганды', 'Қарағанды IT-хабы', 11, 10, 'reg', 25),
    ('ESL38', 1, 'ast', 'eco', 'Эко-лекция и мастер-класс по сортировке', 'Эко-дәріс және сұрыптау шеберлік сыныбы', 'Коворкинг «Astana Hub»', '«Astana Hub» коворкингі', 1, 18, 'one', 30),
    ('ELD39', 2, 'pet', 'elderly', 'Помощь одиноким пожилым с дровами', 'Жалғыз қарттарға отынмен көмек', 'Сбор у ТЦ «Кайрат»', '«Қайрат» СО жанында', 6, 10, 'one', 10),
    ('HML40', 7, 'shy', 'homeless', 'Новогодний праздник в центре «Тёплый дом»', '«Жылы үй» орталығында жаңажылдық мереке', 'Центр адаптации «Тёплый дом»', '«Жылы үй» бейімделу орталығы', 13, 12, 'one', 15),
    ('EDU41', 10, 'alm', 'edu', 'Робототехника для детей из детдома', 'Балалар үйінің балаларына робототехника', 'Детский дом №1, ул. Сейфуллина 24', '№1 балалар үйі', 8, 14, 'reg', 8),
    ('TRE42', 6, 'pav', 'trees', 'Посадка 300 сосен у Иртыша', 'Ертіс жағасында 300 қарағай', 'Лесопарк «Сосновый бор»', '«Қарағайлы орман» саябағы', 16, 10, 'one', 50),
]

# Прошедшие сборы (для журнала явки): (код, org, город, тема, ru, kz, дней назад, нужно)
PAST = [
    ('HIS01', 1, 'ast', 'eco', 'Осенний субботник на Есиле', 'Есілдегі күзгі сенбілік', 75, 25),
    ('HIS02', 6, 'ast', 'trees', 'Посадка лип на Мангилик Ел', 'Мәңгілік Ел даңғылында жөке отырғызу', 62, 30),
    ('HIS03', 3, 'alm', 'animals', 'День открытых дверей в «Лапе»', '«Лапа» есік ашық күні', 55, 15),
    ('HIS04', 10, 'ast', 'it', 'Компьютерные курсы для пенсионеров', 'Зейнеткерлерге компьютер курсы', 48, 12),
    ('HIS05', 2, 'ast', 'elderly', 'Генеральная уборка у ветеранов', 'Ардагерлер үйінде жалпы тазалық', 40, 14),
    ('HIS06', 4, 'kar', 'blood', 'Осенний день донора', 'Күзгі донор күні', 34, 30),
    ('HIS07', 7, 'alm', 'homeless', 'Раздача горячего чая', 'Ыстық шай тарату', 27, 12),
    ('HIS08', 5, 'shy', 'edu', 'Олимпиадный кружок', 'Олимпиада үйірмесі', 21, 10),
    ('HIS09', 11, 'alm', 'sport', 'Осенний полумарафон', 'Күзгі жартылай марафон', 16, 40),
    ('HIS10', 1, 'ast', 'eco', 'Уборка парка «Жеруйык»', '«Жерұйық» саябағын тазалау', 12, 20),
    ('HIS11', 8, 'kar', 'medical', 'Мастер-класс первой помощи', 'Алғашқы көмек шеберлік сыныбы', 9, 18),
    ('HIS12', 10, 'ast', 'it', 'Помощь с eGov в ЦОНе', 'ХҚКО-да eGov көмегі', 5, 10),
]
# В каких прошедших сборах была Аружан и пришла ли она.
PERSONA_PAST = {'HIS01': True, 'HIS02': True, 'HIS03': False, 'HIS04': True, 'HIS05': True,
                'HIS10': True, 'HIS12': True}

# 15 ведущих вузов: (имя как в каталоге, имя kz, город, сайт, обложка, описание сообщества)
UNIVERSITIES = [
    ('Назарбаев Университет', 'Назарбаев Университеті', 'Астана', 'https://nu.edu.kz/', 'nu',
     'Студенческий клуб волонтёров NU: менторство школьников, эко-акции на кампусе и помощь фондам столицы.'),
    ('Казахский национальный университет имени аль-Фараби', 'Әл-Фараби атындағы Қазақ ұлттық университеті', 'Алматы', 'https://farabi.university/', 'kaznu',
     'Самое большое студенческое волонтёрское движение страны: тысячи студентов, десятки направлений — от приютов до забегов.'),
    ('Евразийский национальный университет имени Л.Н. Гумилева', 'Л.Н. Гумилев атындағы Еуразия ұлттық университеті', 'Астана', 'http://www.enu.kz/', 'enu',
     'Волонтёрский центр ЕНУ: помощь ветеранам, донорские дни и сопровождение городских событий.'),
    ('Казахский национальный технический университет имени К.И.Сатпаева', 'Қ.И. Сәтбаев атындағы Қазақ ұлттық техникалық университеті', 'Алматы', 'https://satbayev.university/', 'satbayev',
     'Инженеры-волонтёры Satbayev University: ремонт и благоустройство, IT-помощь НКО.'),
    ('Казахстанско-Британский технический университет', 'Қазақстан-Британ техникалық университеті', 'Алматы', 'https://kbtu.edu.kz/', 'kbtu',
     'KBTU Volunteers: экологические проекты, наставничество и цифровая грамотность.'),
    ('Университет КИМЭП', 'КИМЭП университеті', 'Алматы', 'https://www.kimep.kz/', 'kimep',
     'KIMEP Community Service: английский для школьников, фандрайзинг и социальные проекты.'),
    ('Astana IT University', 'Astana IT University', 'Астана', 'https://astanait.edu.kz/', 'aitu',
     'AITU Volunteers: учим пожилых пользоваться смартфонами, делаем сайты для НКО и выходим на эко-акции Астаны.'),
    ('SDU University', 'SDU University', 'Алматы', 'https://sdu.edu.kz/', 'sdu',
     'Волонтёры SDU: праздники и занятия в детских домах, помощь сельским школам.'),
    ('Казахский национальный педагогический университет имени Абая', 'Абай атындағы Қазақ ұлттық педагогикалық университеті', 'Алматы', 'http://www.kaznpu.kz/', 'kaznpu',
     'Будущие учителя — детям: репетиторство, летние лагеря и читательские клубы.'),
    ('Карагандинский университет имени академика Е.А. Букетова', 'Академик Е.А. Бөкетов атындағы Қарағанды университеті', 'Караганда', 'https://buketov.edu.kz/', 'buketov',
     'Волонтёрское движение Карагандинского университета: донорство, больницы и помощь пожилым.'),
    ('Южно-Казахстанский университет имени М.О. Ауэзова', 'М.Әуезов атындағы Оңтүстік Қазақстан университеті', 'Шымкент', 'https://auezov.edu.kz/', 'auezov',
     'Студенты Ауэзовского университета: культурные фестивали и помощь сельским школам региона.'),
    ('Казахский Университет Международных Отношений и Мировых Языков имени Абылай хана.', 'Абылай хан атындағы Қазақ халықаралық қатынастар және әлем тілдері университеті', 'Алматы', 'https://www.ablaikhan.kz/', 'ablaikhan',
     'Переводчики-волонтёры на международных событиях и языковые клубы для школьников.'),
    ('Казахский агротехнический исследовательский университет имени С.Сейфуллина', 'С.Сейфуллин атындағы Қазақ агротехникалық зерттеу университеті', 'Астана', 'https://kazatu.edu.kz/', 'seifullin',
     'Аграрии-волонтёры: озеленение столицы, посадка деревьев и помощь приютам.'),
    ('Торайгыров университет', 'Торайғыров университеті', 'Павлодар', 'https://tou.edu.kz/', 'toraighyrov',
     'Волонтёры Павлодара: противопаводковые работы на Иртыше и помощь пожилым.'),
    ('Северо-Казахстанский университет имени М. Козыбаева', 'М. Қозыбаев атындағы Солтүстік Қазақстан университеті', 'Петропавловск', 'https://ku.edu.kz/', 'skku',
     'Студенты СКУ: экологические десанты, помощь при паводках и городские субботники.'),
]

CITY_ID_BY_RU = {v: k for k, v in CITY_RU.items()}

# Мероприятия вузовских сообществ: (тема, ru, kz, место-шаблон, через дней)
UNI_EVENTS = [
    ('eco', 'Эко-десант на кампусе', 'Кампуста эко-десант', 'Главный корпус, вход A', 5),
    ('blood', 'Студенческий день донора', 'Студенттік донор күні', 'Медпункт университета', 9),
    ('edu', 'Менторство для школьников', 'Оқушыларға тәлімгерлік', 'Аудитория 210', 7),
    ('it', 'Цифровая грамотность для пенсионеров', 'Зейнеткерлерге цифрлық сауаттылық', 'Компьютерный класс', 4),
    ('elderly', 'Новогодние открытки ветеранам', 'Ардагерлерге жаңа жылдық ашықхат', 'Студенческий центр', 6),
    ('trees', 'Посадка деревьев у общежития', 'Жатақхана жанында ағаш отырғызу', 'Двор общежития №1', 12),
]
AITU_EXTRA_EVENTS = [
    ('it', 'Сайт для приюта за выходные', 'Баспанаға демалыста сайт', 'AITU, коворкинг C1.3', 3),
    ('it', 'Смартфон-клуб для бабушек', 'Әжелерге смартфон клубы', 'AITU, аудитория C1.2.240', 8),
]


# ─────────────────────────────────────────────────────────────────────────────
#  Построение
# ─────────────────────────────────────────────────────────────────────────────

def _phone(rnd):
    return f'+7 7{rnd.randint(0, 9)}{rnd.randint(0, 9)} {rnd.randint(100, 999)} {rnd.randint(10, 99)} {rnd.randint(10, 99)}'


def _make_pool(rnd):
    """90 волонтёров: город, интересы, скрытая надёжность (модели не видна)."""
    cities = ['ast'] * 24 + ['alm'] * 22 + ['kar'] * 10 + ['shy'] * 10 + ['pav'] * 6 + \
             ['pet'] * 6 + ['akt'] * 4 + ['tar'] * 4 + ['ukk'] * 4
    themes = list(COVER_COUNTS)
    pool = []
    for i in range(90):
        name = f'{rnd.choice(FIRST)} {rnd.choice(LAST)}'
        city = cities[i % len(cities)]
        interests = rnd.sample(themes, rnd.randint(1, 3))
        rel = rnd.betavariate(1.8, 4.0) if rnd.random() < 0.3 else rnd.betavariate(5.0, 1.6)
        u = _user(f'demo-sv{i}', full_name=name, role='vol', city_id=city, user_type='user',
                  is_active=True, interests=interests, phone=_phone(rnd),
                  skills=rnd.sample(SKILL_TEXT, rnd.randint(1, 3)))
        pool.append({'user': u, 'rel': rel, 'interests': interests, 'city': city})
    db.session.flush()
    return pool


def _persona():
    return _user('demo-vol', full_name='Аружан Серікқызы', role='vol', city_id='ast',
                 user_type='user', is_active=True, phone='+7 701 555 18 18',
                 interests=['eco', 'animals', 'it', 'trees'],
                 skills=['Организация', 'Фото', 'Английский язык'])


def _gathering(code, owner, org_id, city, theme, ru, kz, place_ru, place_kz, starts, fmt, needed,
               n_cover, status='open', university_id=None, reject_reason=None):
    g = Gathering(code=code, owner_id=owner.id, org_id=org_id, city_id=city, theme=theme,
                  title_ru=ru, title_kz=kz, place_ru=place_ru, place_kz=place_kz,
                  starts_at=starts, format=fmt, needed=needed, status=status, ctx=1.0,
                  image_url=cover(theme, n_cover), university_id=university_id,
                  reject_reason=reject_reason)
    db.session.add(g)
    db.session.flush()
    db.session.add(GatheringCoordinator(gathering_id=g.id, user_id=owner.id, role='owner'))
    return g


def _add_roles(g, theme, rnd):
    roles = []
    for i, (ru, kz, cap, newbie) in enumerate(THEME_ROLES.get(theme, [])):
        r = GatheringRole(gathering_id=g.id, title_ru=ru, title_kz=kz, capacity=cap,
                          newbie=newbie, sort=i)
        db.session.add(r)
        roles.append(r)
    db.session.flush()
    return roles


def _answer(rnd, person, theme):
    bias = 0.8 * person['rel'] + (0.5 if theme in person['interests'] else 0)
    r = rnd.random()
    return 'yes' if r < 0.25 + 0.35 * bias else ('maybe' if r < 0.86 else 'no')


def _fill_roster(g, theme, people, rnd, roles=(), size=None):
    """Реальный ростер: ответы зависят от надёжности и интереса, роли — с запасом."""
    size = size if size is not None else max(4, int(g.needed * rnd.uniform(0.45, 1.05)))
    taken = {}
    chosen = rnd.sample(people, min(size, len(people)))
    for person in chosen:
        u = person['user']
        answer = _answer(rnd, person, theme)
        role_id = None
        if roles and answer in ('yes', 'maybe') and rnd.random() < 0.7:
            role = rnd.choice(roles)
            # Одно место роли всегда оставляем свободным: на демо видно живой добор,
            # а одноместные роли («Фотограф») достаются тому, кто запишется сам.
            if not role.capacity or taken.get(role.id, 0) < role.capacity - 1:
                taken[role.id] = taken.get(role.id, 0) + 1
                role_id = role.id
        db.session.add(Participant(
            gathering_id=g.id, user_id=u.id, name=u.full_name, phone=u.phone, answer=answer,
            hist_total_at_rsvp=u.trust_total or 0, hist_came_at_rsvp=u.trust_came or 0,
            answered_at=_now() - timedelta(hours=rnd.randint(2, 120)), role_id=role_id))
    return chosen


def _seed_past(pool, persona, owners, rnd):
    """Прошедшие сборы: RSVP → явка → finalize_gathering (журнал, часы, бейджи)."""
    from services.forecast import finalize_gathering
    for n, (code, org_id, city, theme, ru, kz, days_ago, needed) in enumerate(PAST):
        starts = _naive(_at(-days_ago, 10))
        g = _gathering(code, owners[org_id], ORG_ID[org_id], city, theme, ru, kz, CITY_RU[city], CITY_RU[city],
                       starts, 'one', needed, n)
        local = [p for p in pool if p['city'] == city] or pool
        invited = rnd.sample(local, min(len(local), rnd.randint(int(needed * 0.6), needed + 4)))
        for person in invited:
            u = person['user']
            match = theme in person['interests']
            answer = _answer(rnd, person, theme)
            score = (person['rel'] - 0.5) * 2.2 + 0.45 * match + rnd.gauss(0, 0.28) + \
                {'yes': 0.55, 'maybe': -0.15, 'no': -1.6}[answer]
            came = score > 0
            db.session.add(Participant(
                gathering_id=g.id, user_id=u.id, name=u.full_name, answer=answer,
                presence='came' if came else None,
                hist_total_at_rsvp=u.trust_total or 0, hist_came_at_rsvp=u.trust_came or 0,
                answered_at=starts - timedelta(days=2), checked_in_at=starts if came else None))
        if code in PERSONA_PAST:
            came = PERSONA_PAST[code]
            db.session.add(Participant(
                gathering_id=g.id, user_id=persona.id, name=persona.full_name, answer='yes',
                presence='came' if came else None,
                hist_total_at_rsvp=persona.trust_total or 0, hist_came_at_rsvp=persona.trust_came or 0,
                answered_at=starts - timedelta(days=3), checked_in_at=starts if came else None))
        db.session.commit()
        finalize_gathering(g)


# Номера НКО в данных витрины (1–12) — ЛОГИЧЕСКИЕ: НКО №N принадлежит demo-org{N}.
# Настоящие id в базе могут отличаться (в проде базовые НКО восстановлены с id 6–10),
# поэтому id никогда не задаём явно, а находим по владельцу. Заполняется в _seed_orgs.
ORG_ID = {}


def _seed_orgs(rnd):
    owners = {}
    # Базовый сид вставляет НКО с явными id, а в Postgres это не двигает
    # последовательность: первая НКО без id получила бы занятый id 1.
    if db.engine.dialect.name == 'postgresql':
        db.session.execute(db.text(
            "SELECT setval(pg_get_serial_sequence('orgs', 'id'), COALESCE(MAX(id), 1)) FROM orgs"))
    for oid, name, cat, city, verified, about_ru, about_kz in NEW_ORGS:
        owner = _user(f'demo-org{oid}', full_name=name, role='org', city_id=city,
                      user_type='user', is_active=True)
        if Org.query.filter_by(owner_id=owner.id).first() is None:
            db.session.add(Org(name=name, cat=cat, city_id=city, verified=verified,
                               about_ru=about_ru, about_kz=about_kz, owner_id=owner.id))
    db.session.flush()
    ORG_ID.clear()
    for oid in range(1, 13):
        owner = User.query.filter_by(device_id=f'demo-org{oid}').first()
        org = owner and Org.query.filter_by(owner_id=owner.id).first()
        if org is None:
            raise RuntimeError(f'Нет НКО demo-org{oid} — сначала базовый сид')
        ORG_ID[oid] = org.id
        owners[oid] = owner
        address, insta, phone, photo_themes = ORG_EXTRA.get(oid, ('', '', '', [org.cat]))
        org.office_address = f'{CITY_RU.get(org.city_id, "")}, {address}'.strip(', ')
        org.contacts = {'instagram': insta, 'telegram': insta, 'phone': phone,
                        'general': f'hello@{insta.strip("@").replace("_", "")}.kz'}
        org.photos = [cover(t, k) for t in photo_themes for k in range(3)][:6]
        org.coordinators_public = [{'name': nm, 'contact': f'{insta}_team'}
                                   for nm in rnd.sample(ORG_COORDS, 2)]
        org.map_url = 'https://2gis.kz/'
    db.session.flush()
    return owners


def _seed_upcoming(pool, persona, owners, coord, rnd):
    events = {}
    for n, (code, org_id, city, theme, ru, kz, pru, pkz, days, hh, fmt, needed) in enumerate(UPCOMING):
        owner = owners[org_id] if org_id else coord
        g = _gathering(code, owner, ORG_ID.get(org_id), city, theme, ru, kz, pru, pkz, _at(days, hh), fmt, needed, n + 1)
        roles = _add_roles(g, theme, rnd) if n % 3 != 2 else []
        local = [p for p in pool if p['city'] == city]
        others = [p for p in pool if p['city'] != city]
        people = local + rnd.sample(others, min(len(others), 8))
        _fill_roster(g, theme, people, rnd, roles)
        events[code] = (g, roles)
    db.session.flush()

    # Записи Аружан на ближайшие сборы — «Мои мероприятия» не пустые.
    for code, answer, role_idx in (('ESL01', 'yes', 2), ('PAW14', 'yes', 0), ('ITD35', 'yes', 0),
                                   ('SRY05', 'maybe', None), ('ESL38', 'yes', None)):
        g, roles = events[code]
        role_id = None
        if roles and role_idx is not None and role_idx < len(roles):
            role = roles[role_idx]
            busy = sum(1 for p in g.participants if p.role_id == role.id and p.answer in ('yes', 'maybe'))
            role_id = role.id if not role.capacity or busy < role.capacity else None
        db.session.add(Participant(gathering_id=g.id, user_id=persona.id, name=persona.full_name,
                                   phone=persona.phone, answer=answer, role_id=role_id,
                                   hist_total_at_rsvp=persona.trust_total or 0,
                                   hist_came_at_rsvp=persona.trust_came or 0,
                                   answered_at=_now() - timedelta(hours=20)))
    db.session.flush()
    return events


def _seed_applications(pool, persona, events, rnd):
    """Заявки волонтёров в штаб: у НКО «Чистый двор» и у координатора."""
    messages = [
        'Хочу помочь, есть опыт субботников в универе.',
        'Могу взять с собой фотоаппарат и сделать репортаж.',
        'Есть машина, могу подвезти инвентарь.',
        'Впервые хочу поучаствовать, подскажите, что взять с собой?',
        'Работаю вожатой летом, хорошо лажу с детьми.',
        'Учусь на медика, могу дежурить на медпосте.',
        'Приду с другом, мы оба свободны в выходные.',
    ]
    targets = ['ESL01', 'BTN02', 'PLS03', 'ESL38', 'KRG07', 'ELD11', 'PAW14']
    for code in targets:
        g, _ = events[code]
        in_roster = {p.user_id for p in g.participants}
        candidates = [p['user'] for p in pool if p['user'].id not in in_roster]
        for k, u in enumerate(rnd.sample(candidates, 4)):
            status = 'pending' if k < 2 else ('accepted' if k == 2 else 'declined')
            db.session.add(Application(
                gathering_id=g.id, applicant_id=u.id, org_id=g.org_id,
                skills=rnd.sample(APP_SKILLS, rnd.randint(1, 3)), message=rnd.choice(messages),
                status=status, name=u.full_name, phone=u.phone, city_id=u.city_id,
                created_at=_now() - timedelta(hours=rnd.randint(3, 72)),
                decided_at=None if status == 'pending' else _now() - timedelta(hours=2)))
    g, _ = events['PLS03']
    db.session.add(Application(gathering_id=g.id, applicant_id=persona.id, org_id=g.org_id,
                               skills=['org', 'photo'], status='pending', name=persona.full_name,
                               phone=persona.phone, city_id='ast',
                               message='Живу рядом, могу объяснить соседям правила сортировки.'))
    db.session.flush()


def _seed_moderation(pool, coord, owners, rnd):
    """Очереди админки: сборы на проверке, отклонённый сбор, заявки НКО и на роль, жалобы."""
    pending = [
        ('MOD01', 'ast', 'eco', 'Уборка у озера Малый Талдыколь', 'Кіші Талдыкөл көлін тазалау', 'Озеро Малый Талдыколь', 7),
        ('MOD02', 'alm', 'animals', 'Выгул собак из приюта', 'Баспанадағы иттерді серуендету', 'Сквер у Арбата', 5),
        ('MOD03', 'shy', 'edu', 'Шахматный клуб для детей', 'Балаларға шахмат клубы', 'Дворец школьников', 9),
    ]
    for n, (code, city, theme, ru, kz, place, days) in enumerate(pending):
        owner = pool[n * 7]['user']
        owner.role = 'coord'
        _gathering(code, owner, None, city, theme, ru, kz, place, place, _at(days, 11), 'one', 15, n,
                   status='pending')
    _gathering('MOD04', coord, None, 'pet', 'sport', 'Ночной забег без согласования', 'Келісілмеген түнгі жүгіріс',
               'Центральная площадь', 'Орталық алаң', _at(4, 22), 'one', 30, 0, status='rejected',
               reject_reason='Нужно письмо-согласование акимата для массового забега. Приложите его и отправьте сбор повторно.')

    # Заявки на роль организатора.
    for k, text in ((10, 'Веду студенческий эко-клуб, хочу публиковать наши субботники.'),
                    (23, 'Организую помощь приюту в Караганде, нужен штаб для записи волонтёров.')):
        u = pool[k]['user']
        if RoleRequest.query.filter_by(user_id=u.id).first() is None:
            db.session.add(RoleRequest(user_id=u.id, requested_role='coord', status='pending', message=text,
                                       created_at=_now() - timedelta(hours=rnd.randint(2, 30))))

    # Заявки на вступление НКО в платформу.
    applications = [
        ('demo-nko-a1', 'Дария Ахметова', {'legalName': 'ОФ «Мир без барьеров»', 'legalForm': 'Общественный фонд',
         'bin': '210940012345', 'legalAddress': 'г. Астана, ул. Сыганак 18', 'representativeName': 'Ахметова Дария Сериковна',
         'authority': 'Устав, приказ о назначении директора №4 от 12.03.2024', 'email': 'info@mirbezbarierov.kz',
         'phone': '+7 701 222 33 44', 'aboutRu': 'Инклюзивные мероприятия и сопровождение людей с инвалидностью.',
         'publicContact': '@mir_bez_barierov', 'cityId': 'ast', 'cat': 'medical'}),
        ('demo-nko-a2', 'Ринат Жаксылыков', {'legalName': 'ОО «Зелёный Шымкент»', 'legalForm': 'Общественное объединение',
         'bin': '190540098765', 'legalAddress': 'г. Шымкент, пр. Тауке хана 33', 'representativeName': 'Жаксылыков Ринат Ерланович',
         'authority': 'Протокол общего собрания №2 от 01.02.2025', 'email': 'green.shymkent@mail.kz',
         'phone': '+7 702 444 55 66', 'aboutRu': 'Озеленение дворов и школ, экопросвещение.',
         'publicContact': '@green_shymkent', 'cityId': 'shy', 'cat': 'trees'}),
    ]
    for device, name, data in applications:
        u = _user(device, full_name=name, role='vol', city_id=data['cityId'], user_type='user', is_active=True)
        if OrgApplication.query.filter_by(user_id=u.id).first() is None:
            data.update(authorityConfirmed=True, dataConsent=True, declarationVersion='nko-2026-11-05')
            db.session.add(OrgApplication(user_id=u.id, pending_user_id=u.id, pending_bin=data['bin'],
                                          data=data, status='pending',
                                          created_at=_now() - timedelta(hours=rnd.randint(4, 40))))
    # У жалоб есть автор из демо-пула (и цель у жалобы на сбор): так их находит и
    # удаляет purge_demo_data, а модератор видит, на что именно жалуются.
    mod01 = Gathering.query.filter_by(code='MOD01').first()
    for k, (target, target_id, ru, kz, count) in enumerate((
            ('event', mod01.id if mod01 else None, 'В описании сбора просят перевести деньги на карту',
             'Сипаттамада картаға ақша аударуды сұрайды', 2),
            ('message', None, 'Навязчивая реклама в личных сообщениях', 'Жеке хабарламадағы жарнама', 1))):
        db.session.add(Report(target_type=target, target_id=target_id, text_ru=ru, text_kz=kz, count=count,
                              status='open', reporter_id=pool[40 + k]['user'].id))
    db.session.flush()


def _seed_social(pool, persona, coord, owners, rnd):
    reviews = [
        (5, 'Отлично организовано: всё объяснили, выдали перчатки и чай. Приду ещё!'),
        (5, 'Очень душевная команда, новичку было совсем не страшно.'),
        (4, 'Хорошо, но начали на 20 минут позже. В остальном — супер.'),
        (5, 'Видно, что люди делают это не для галочки. Спасибо!'),
        (4, 'Понравилось, только хотелось бы больше инвентаря.'),
    ]
    for org_id in (ORG_ID[k] for k in owners):
        authors = rnd.sample(pool, rnd.randint(2, 4))
        for person in authors:
            rating, text = rnd.choice(reviews)
            if OrgReview.query.filter_by(org_id=org_id, user_id=person['user'].id).first() is None:
                db.session.add(OrgReview(org_id=org_id, user_id=person['user'].id, rating=rating, text=text,
                                         created_at=_now() - timedelta(days=rnd.randint(1, 60))))
        for person in rnd.sample(pool, rnd.randint(8, 25)):
            if Follow.query.filter_by(user_id=person['user'].id, org_id=org_id).first() is None:
                db.session.add(Follow(user_id=person['user'].id, org_id=org_id))
    for org_id in (ORG_ID[k] for k in (1, 3, 6, 10)):
        if Follow.query.filter_by(user_id=persona.id, org_id=org_id).first() is None:
            db.session.add(Follow(user_id=persona.id, org_id=org_id))
    db.session.add(OrgReview(org_id=ORG_ID[1], user_id=persona.id, rating=5,
                             text='Мой первый субботник! Боялась идти одна, а там 20 человек и очень тёплая атмосфера.'))

    # Диалоги Аружан.
    convos = [
        ('Чистый двор', 'nko', owners[1], [
            (False, 'Аружан, привет! Ты записалась фотографом на уборку набережной 🙌', 300),
            (True, 'Да! Камеру свою возьму. Где встречаемся?', 290),
            (False, 'У моста Арнау, в 10:00. Будет штаб с жёлтым флагом.', 288),
            (True, 'Супер, до встречи!', 285)]),
        ('Асхат Жумабеков', 'coordinator', coord, [
            (False, 'Видел, что ты в AITU-сообществе. Поможешь на смартфон-клубе для бабушек?', 1500),
            (True, 'Конечно, позову ещё двоих одногруппников', 1480)]),
        ('Код будущего', 'nko', owners[10], [
            (False, 'Спасибо за курс для пенсионеров! Апашки просили передать — вы лучшие ❤', 4300)]),
    ]
    for title, role, other, msgs in convos:
        convo = Conversation(title=title, role=role)
        db.session.add(convo)
        db.session.flush()
        db.session.add(ConversationMember(conversation_id=convo.id, user_id=persona.id))
        db.session.add(ConversationMember(conversation_id=convo.id, user_id=other.id))
        for me, txt, mins in msgs:
            db.session.add(Message(conversation_id=convo.id, sender_id=persona.id if me else other.id,
                                   body=txt, created_at=_now() - timedelta(minutes=mins)))

    notifs = {
        persona: [
            ('reminder', 'Завтра в 18:00 — «Эко-лекция и мастер-класс по сортировке»', 'Ертең 18:00 — «Эко-дәріс және сұрыптау шеберлік сыныбы»'),
            ('event', '«Жасыл Ел Астана» открыли новый сбор: посадка аллеи', '«Жасыл Ел Астана» жаңа жиын ашты'),
            ('system', 'Ваше участие в сообществе Astana IT University подтверждено', 'Astana IT University қауымдастығына қатысуыңыз расталды'),
            ('system', '«Код будущего» подтвердили ваши 4 часа', '«Код будущего» 4 сағатыңызды растады'),
            ('answer', 'Заявка на «Раздельный сбор в ЖК «Хайвил»» отправлена организатору', 'Өтінім ұйымдастырушыға жіберілді'),
        ],
        owners[1]: [
            ('answer', 'Новая заявка: «Раздельный сбор в ЖК «Хайвил»» — Аружан Серікқызы', 'Жаңа өтінім: Аружан Серікқызы'),
            ('answer', '12 человек ответили «Приду» на «Уборка набережной Есиля»', '12 адам «Келемін» деп жауап берді'),
            ('system', 'Ваша организация подтверждена модератором erik', 'Ұйымыңызды erik модераторы растады'),
        ],
    }
    admin = User.query.filter_by(device_id='demo-admin').first()
    if admin is not None:
        notifs[admin] = [
            ('system', 'Новых заявок НКО на проверке: 2', 'Тексерудегі жаңа ҮЕҰ өтінімдері: 2'),
            ('system', 'Сборов ждут модерации: 3', 'Модерацияны күтетін жиындар: 3'),
        ]
    for user, rows in notifs.items():
        for k, (ntype, ru, kz) in enumerate(rows):
            db.session.add(Notification(user_id=user.id, type=ntype, text_ru=ru, text_kz=kz,
                                        read=k >= 3, created_at=_now() - timedelta(hours=k * 5 + 1)))
    db.session.flush()


def _card(n):
    path = DEMO_ASSETS / f'student_card_{n}.png'
    return path.read_bytes() if path.exists() else None


def _seed_universities(pool, persona, coord, rnd):
    by_name = {u.name: u for u in University.query.all()}
    manager_names = ['Гульмира Сапарова', 'Дмитрий Ковалёв', 'Айжан Темирова', 'Бауыржан Исаев',
                     'Елена Ким', 'Марат Жунусов', 'Сауле Нуржанова', 'Олег Цой']
    unis = []
    for i, (name, name_kz, city, site, slug, about) in enumerate(UNIVERSITIES):
        row = by_name.get(name)
        if row is None:
            row = University(name=name, city=city)
            db.session.add(row)
        row.name_kz, row.city, row.website, row.about = name_kz, city, site, about
        row.image_url = f'{UNI_COVERS}/{slug}.jpg'
        row.logo_url = f'{UNI_LOGOS}/{slug}.png'
        if slug == 'aitu':
            manager = coord
        else:
            manager = _user(f'demo-um{i}', full_name=manager_names[i % len(manager_names)], role='coord',
                            city_id=CITY_ID_BY_RU.get(city, 'ast'), user_type='user', is_active=True)
        row.manager_id = manager.id
        unis.append((row, slug, manager))
    db.session.flush()

    for i, (row, slug, manager) in enumerate(unis):
        city_id = CITY_ID_BY_RU.get(row.city, 'ast')
        local = [p for p in pool if p['city'] == city_id] or pool
        members = rnd.sample(local, min(len(local), rnd.randint(5, 12)))
        for person in members:
            u = person['user']
            if UniversityMembership.query.filter_by(user_id=u.id).first() is not None:
                continue   # один вуз на человека — как в жизни
            db.session.add(UniversityMembership(
                university_id=row.id, user_id=u.id, full_name=u.full_name, phone=u.phone or _phone(rnd),
                status='approved', verification_method='student_card',
                created_at=_now() - timedelta(days=rnd.randint(10, 90)),
                decided_at=_now() - timedelta(days=rnd.randint(1, 9)), decided_by=manager.id))
        db.session.flush()
        approved = [m.user_id for m in UniversityMembership.query.filter_by(university_id=row.id, status='approved')]
        member_people = [p for p in pool if p['user'].id in approved]

        plan = list(UNI_EVENTS)
        rnd.shuffle(plan)
        plan = plan[:2] + (AITU_EXTRA_EVENTS if slug == 'aitu' else [])
        for k, (theme, ru, kz, place, days) in enumerate(plan):
            g = _gathering(f'U{i:02d}{k}', manager, None, city_id, theme, ru, kz,
                           f'{place}', f'{place}', _at(days + k, 15), 'one', rnd.choice([10, 15, 20]),
                           i + k, university_id=row.id)
            roles = _add_roles(g, theme, rnd) if k == 0 else []
            if member_people:
                _fill_roster(g, theme, member_people, rnd, roles, size=min(len(member_people), rnd.randint(4, 9)))
            if slug == 'aitu' and k in (0, 2):
                db.session.add(Participant(gathering_id=g.id, user_id=persona.id, name=persona.full_name,
                                           phone=persona.phone, answer='yes',
                                           hist_total_at_rsvp=persona.trust_total or 0,
                                           hist_came_at_rsvp=persona.trust_came or 0,
                                           answered_at=_now() - timedelta(hours=6)))

        if slug == 'aitu':
            if UniversityMembership.query.filter_by(user_id=persona.id).first() is None:
                db.session.add(UniversityMembership(
                    university_id=row.id, user_id=persona.id, full_name=persona.full_name, phone=persona.phone,
                    status='approved', verification_method='student_card', student_card=_card(1),
                    student_card_mime='image/png', created_at=_now() - timedelta(days=12),
                    decided_at=_now() - timedelta(days=11), decided_by=coord.id))
            # Заявки на проверке — координатор AITU (demo-coord) видит их со студбилетами.
            for n, (device, name) in enumerate((('demo-st1', 'Нурдаулет Касымов'),
                                                ('demo-st2', 'Алия Бекмуратова'),
                                                ('demo-st3', 'Егор Смирнов')), start=1):
                u = _user(device, full_name=name, role='vol', city_id='ast', user_type='user',
                          is_active=True, phone=_phone(rnd), interests=['it', 'edu'])
                if UniversityMembership.query.filter_by(user_id=u.id).first() is None:
                    card = _card(n + 1)
                    db.session.add(UniversityMembership(
                        university_id=row.id, user_id=u.id, full_name=name, phone=u.phone,
                        status='pending', verification_method='student_card', student_card=card,
                        student_card_mime='image/png' if card else None,
                        created_at=_now() - timedelta(hours=n * 7)))
    db.session.flush()


# Переименования, которые нужно донести и до уже засеянных баз (seed-demo без --reset).
# Платформа не организует сбор денег, вещей и продуктов — такие формулировки убраны.
ROLE_RENAMES = {
    'Сортировка вещей': ('Помощь на кухне', 'Асханада көмек'),
    'Сбор и упаковка': ('Пункт размещения', 'Орналастыру пункті'),
}
TITLE_FIXES = {
    # код: (title_ru, title_kz, place_ru | None, place_kz | None)
    'WRM26': ('Горячий обед в пункте обогрева', 'Жылыну пунктінде ыстық түскі ас', 'Пункт обогрева, ул. Абая 90', None),
    'OLD07': ('Горячий обед в пункте обогрева', 'Жылыну пунктінде ыстық түскі ас', None, None),
    'MOD02': ('Выгул собак из приюта', 'Баспанадағы иттерді серуендету', None, None),
}


def _aware(dt):
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _valid_cover(url):
    """Путь обложки темы, если файл есть в COVER_COUNTS; иначе — существующий вариант той же темы."""
    if not url or not url.startswith(COVERS + '/'):
        return url
    name = url[len(COVERS) + 1:].rsplit('.', 1)[0]
    theme, _, k = name.partition('-')
    if theme not in COVER_COUNTS:
        return url
    n = int(k) - 1 if k.isdigit() else 0
    return cover(theme, n)


def sync_showcase():
    """Доносит текущие тексты и обложки до уже засеянной витрины. Идемпотентно."""
    from seed import ORGS
    changed = 0

    def put(obj, **fields):
        nonlocal changed
        for key, value in fields.items():
            if value is not None and getattr(obj, key) != value:
                setattr(obj, key, value)
                changed += 1

    for oid, _name, _cat, _city, _verified, about_ru, about_kz in list(ORGS) + list(NEW_ORGS):
        owner = User.query.filter_by(device_id=f'demo-org{oid}').first()
        org = owner and Org.query.filter_by(owner_id=owner.id).first()
        if org is not None:
            put(org, about_ru=about_ru, about_kz=about_kz,
                photos=[_valid_cover(x) for x in (org.photos or [])] or None)
    fixes = dict(TITLE_FIXES)
    for code, _org, _city, _theme, ru, kz, pru, pkz, *_rest in UPCOMING:
        fixes[code] = (ru, kz, pru, pkz)
    for code, (ru, kz, pru, pkz) in fixes.items():
        g = Gathering.query.filter_by(code=code).first()
        if g is not None:
            put(g, title_ru=ru, title_kz=kz, place_ru=pru, place_kz=pkz)
    # Базовый сид раньше писал абсолютные даты (июль 2026): такие открытые события
    # уже в прошлом, но висят в начале ленты. Переносим их на дату от сегодняшнего дня.
    from seed import EVENTS, COMMUNITY_EVENTS, _in_days
    now = _now()
    plan = {e[0]: (e[8], e[9], e[10]) for e in EVENTS}
    plan.update({e[0]: (e[7], e[8], e[9]) for e in COMMUNITY_EVENTS})
    plan['PARK18'] = (1, 10, 0)
    for code, (days, hh, mm) in plan.items():
        g = Gathering.query.filter_by(code=code, status='open').first()
        if g is not None and _aware(g.starts_at) < now:
            put(g, starts_at=_in_days(days, hh, mm))
    for g in Gathering.query.filter(Gathering.image_url.like(COVERS + '/%')):
        put(g, image_url=_valid_cover(g.image_url))
    for old, (ru, kz) in ROLE_RENAMES.items():
        for role in GatheringRole.query.filter_by(title_ru=old):
            put(role, title_ru=ru, title_kz=kz)
    by_name = {u.name: u for u in University.query.all()}
    for name, _kz, _city, _site, slug, about in UNIVERSITIES:
        if name in by_name:
            put(by_name[name], about=about, image_url=f'{UNI_COVERS}/{slug}.jpg',
                logo_url=f'{UNI_LOGOS}/{slug}.png')
    db.session.commit()
    return changed


def seed_showcase():
    if Gathering.query.filter_by(code=MARKER).first():
        changed = sync_showcase()
        print(f'Витрина уже засеяна — синхронизировал тексты и обложки ({changed} изм.)')
        return
    rnd = random.Random(RND_SEED)
    coord = User.query.filter_by(device_id='demo-coord').first()
    if coord is None:
        print('Нет demo-coord — сначала базовый сид')
        return

    owners = _seed_orgs(rnd)
    pool = _make_pool(rnd)
    persona = _persona()
    db.session.commit()

    _seed_past(pool, persona, owners, rnd)
    events = _seed_upcoming(pool, persona, owners, coord, rnd)
    _seed_applications(pool, persona, events, rnd)
    _seed_universities(pool, persona, coord, rnd)
    _seed_moderation(pool, coord, owners, rnd)
    _seed_social(pool, persona, coord, owners, rnd)

    # Маркер идемпотентности: скрытый (deleted) сбор, который никто не видит.
    _gathering(MARKER, coord, None, 'ast', 'eco', 'marker', 'marker', '-', '-', _at(-400), 'one', 1, 0,
               status='deleted')
    db.session.commit()

    from services.forecast import invalidate
    invalidate()
    print(f'Витрина: {Org.query.count()} НКО, '
          f'{Gathering.query.filter(Gathering.status == "open").count()} открытых сборов, '
          f'{Gathering.query.filter(Gathering.status == "done").count()} завершённых, '
          f'{UniversityMembership.query.count()} участников вузов. '
          f'Аружан: {persona.hours_total} ч, надёжность {persona.reliability}%')
