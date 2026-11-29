"""Стартовые данные: то, что нельзя получить из реестров автоматически (кандидаты, права, альтернативы в РФ,
допущения модели). Факты об исследованиях (даты, статус, N, причина остановки) подтягиваются из реестра командой `enrich`."""

SOURCES = {
    "org": ("Справочник КИ организаторов (Prostate_Cancer_Trial_Registry.xlsx, версия 21.11.2026)",
            "https://disk.yandex.ru/d/NH6u6Gr4hYk0FQ", "RU", "guideline", "Значения перенесены организаторами из первичных публикаций"),
    "ctgov": ("ClinicalTrials.gov API v2", "https://clinicaltrials.gov/data-api/api", "US", "registry", None),
    "openfda": ("openFDA Drugs@FDA", "https://api.fda.gov/drug/drugsfda.json", "US", "regulator", "Первоисточник по одобрениям FDA"),
    "jrct": ("jRCT (Japan Registry of Clinical Trials)", "https://jrct.mhlw.go.jp/", "JP", "registry", "Импорт выгрузки; API нет"),
    "cde": ("CDE: платформа регистрации КИ", "http://www.chinadrugtrials.org.cn/", "CN", "registry", "Импорт выгрузки; API нет"),
    "az": ("AstraZeneca: пресс-релиз об одобрении Truqap (2026)",
           "https://www.astrazeneca.com/media-centre/press-releases/2026/truqap-approved-in-us-for-prostate-cancer.html", "US", "company", None),
    "pfe": ("Pfizer Q3'26 earnings (разбор AllSci)",
            "https://allsci.com/news/earnings-call-insights/pfizer-earnings-q326-elrexfios-second-phase-iii/", "US", "news", "Вторичный источник"),
    "bioworld": ("BioWorld: NMPA одобрило резвилутамид",
                 "https://www.bioworld.com/articles/520593-chinas-nmpa-grants-nod-to-hengruis-ar-inhibitor-for-prostate-cancer", "CN", "news", "Вторичный источник"),
    "kapr": ("Каприн и соавт., Онкопомощь в России за 2024 г.", "https://glavonco.ru/upload/onco2024.pdf", "RU", "statistics", None),
}

# (inn_ru, inn_en, класс, [(алиас, тип, язык)])
DRUGS_EN = {
    "абиратерон": ("abiraterone", [("Zytiga", "brand", "en"), ("Yonsa", "brand", "en"), ("abiraterone acetate", "inn", "en")]),
    "апалутамид": ("apalutamide", [("Erleada", "brand", "en"), ("JNJ-56021927", "code", "en"), ("ARN-509", "code", "en")]),
    "бикалутамид": ("bicalutamide", [("Casodex", "brand", "en")]),
    "гозерелин": ("goserelin", [("Zoladex", "brand", "en")]),
    "даролутамид": ("darolutamide", [("Nubeqa", "brand", "en"), ("ODM-201", "code", "en"), ("BAY 1841788", "code", "en")]),
    "дегареликс": ("degarelix", [("Firmagon", "brand", "en"), ("FE200486", "code", "en")]),
    "деносумаб": ("denosumab", [("Xgeva", "brand", "en")]),
    "доцетаксел": ("docetaxel", [("Taxotere", "brand", "en")]),
    "золедроновая кислота": ("zoledronic acid", [("Zometa", "brand", "en")]),
    "кабазитаксел": ("cabazitaxel", [("Jevtana", "brand", "en"), ("XRP6258", "code", "en")]),
    "карбоплатин": ("carboplatin", []),
    "лейпрорелин": ("leuprorelin", [("leuprolide", "inn", "en"), ("Lupron", "brand", "en"), ("Eligard", "brand", "en"), ("TAP-144", "code", "en"), ("Abbott 43818", "code", "en")]),
    "лютеция-177 випивотид тетраксетан": ("lutetium Lu 177 vipivotide tetraxetan",
                                          [("177Lu-PSMA-617", "code", "en"), ("Pluvicto", "brand", "en"), ("lutetium", "inn", "en"), ("AAA617", "code", "en"), ("PSMA-617", "code", "en")]),
    "митоксантрон": ("mitoxantrone", []),
    "нилутамид": ("nilutamide", []),
    "нирапариб": ("niraparib", [("Zejula", "brand", "en"), ("Akeega", "brand", "en"), ("MK-4827", "code", "en")]),
    "олапариб": ("olaparib", [("Lynparza", "brand", "en"), ("AZD2281", "code", "en"), ("KU-0059436", "code", "en")]),
    "пембролизумаб": ("pembrolizumab", [("Keytruda", "brand", "en"), ("MK-3475", "code", "en")]),
    "преднизон": ("prednisone", []),
    "радия-223 дихлорид": ("radium-223 dichloride", [("Xofigo", "brand", "en"), ("radium 223", "inn", "en")]),
    "релуголикс": ("relugolix", [("Orgovyx", "brand", "en"), ("TAK-385", "code", "en")]),
    "талазопариб": ("talazoparib", [("Talzenna", "brand", "en"), ("BMN-673", "code", "en")]),
    "трипторелин": ("triptorelin", [("Diphereline", "brand", "en")]),
    "флутамид": ("flutamide", []),
    "энзалутамид": ("enzalutamide", [("Xtandi", "brand", "en"), ("MDV3100", "code", "en")]),
    "цисплатин": ("cisplatin", []), "этопозид": ("etoposide", []), "преднизолон": ("prednisolone", []),
}

# Новые молекулы-кандидаты
NEW_DRUGS = {
    "капивасертиб": ("capivasertib", "ингибитор AKT", [("Truqap", "brand", "en"), ("AZD5363", "code", "en")]),
    "резвилутамид": ("rezvilutamide", "ARPI", [("SHR3680", "code", "en"), ("艾瑞恩", "cn", "zh"), ("AiRuiEn", "brand", "en")]),
    "меврометостат": ("mevrometostat", "ингибитор EZH2", [("PF-06821497", "code", "en")]),
    "опевесостат": ("opevesostat", "ингибитор CYP11A1", [("MK-5684", "code", "en"), ("ODM-208", "code", "en")]),
}

COHORTS = [  # id, name, parent, stage, M, hormone, line, biomarker, ru_patients, kind, note
    ("C00", "РПЖ, подтверждённый (все)", None, "любая", "любые", "любая", "любая", None, None, None,
     "Контингент 343 636 - это пациенты на учёте, а не получающие терапию"),
    ("C01", "M0 без кастрационной резистентности (вкл. N1M0), локализованный/местнораспространённый", "C00", "I–IVA", "M0", "чувствительный", "—", None, None, None, ""),
    ("C02", "Биохимический рецидив", "C01", "после радикального лечения", "M0", "чувствительный", "—", "PSADT", None, None, ""),
    ("C03", "mHSPC (M1, гормоночувствительный)", "C00", "IVB", "M1", "чувствительный", "1-я линия", None, None, None,
     "Не получать умножением контингента на долю IV стадии"),
    ("C04", "mHSPC PTEN-дефицитный", "C03", "IVB", "M1", "чувствительный", "1-я линия", "PTEN (ИГХ)", None, None, "Расчёт в модели РФ"),
    ("C05", "nmCRPC (M0, кастрационно-резистентный)", "C00", "M0 CRPC", "M0", "резистентный", "—", "PSADT ≤10 мес", None, None, ""),
    ("C06", "mCRPC (M1, кастрационно-резистентный)", "C00", "M1 CRPC", "M1", "резистентный", "после ARPI/таксана", None, None, None, ""),
    ("C07", "mCRPC BRCA1/2 или HRR", "C06", "M1 CRPC", "M1", "резистентный", "после ARPI", "BRCA1/2, HRR", None, None, ""),
    ("C08", "mCRPC PSMA+", "C06", "M1 CRPC", "M1", "резистентный", "после ARPI ± таксана", "PSMA-PET", None, None, ""),
]

# Что уже доступно в РФ (из листа «Регистрация РФ»). weight: 1 = инструкция прочитана и показание подтверждено; 0.5 = не подтверждено
RU_ALTERNATIVES = [
    ("C03", "апалутамид", "Эрлеада + АДТ (мГЧРПЖ)", 1.0, "ОХЛП J&J 29.08.2024"),
    ("C03", "даролутамид", "Нубека + АДТ ± доцетаксел (мГЧРПЖ)", 1.0, "ОХЛП Bayer, действует с 12.01.2026"),
    ("C03", "абиратерон", "Зитига + преднизон + АДТ", 0.5, "ОХЛП 24.06.2025; полный текст не получен"),
    ("C03", "энзалутамид", "Кстанди", 0.5, "Архивная инструкция; актуальное показание не подтверждено"),
    ("C03", "доцетаксел", "Доцетаксел + АДТ", 0.5, "Файл инструкции недоступен"),
    ("C05", "апалутамид", "Эрлеада (нмКРРПЖ высокого риска)", 1.0, "ОХЛП J&J"),
    ("C05", "даролутамид", "Нубека (нмКРРПЖ высокого риска)", 1.0, "ОХЛП Bayer"),
    ("C05", "энзалутамид", "Кстанди", 0.5, "Архивная инструкция"),
    ("C06", "кабазитаксел", "Кабазитаксел + преднизолон (после доцетаксела)", 1.0, "ОХЛП ЭВЕР Фарма"),
    ("C06", "олапариб", "Линпарза (HRR-mut мКРРПЖ; + абиратерон)", 1.0, "ОХЛП AstraZeneca 07.12.2023"),
    ("C06", "талазопариб", "Талценна + энзалутамид", 1.0, "ОХЛП Pfizer"),
    ("C06", "радий-223", "Ксофиго (кости без висцеральных)", 1.0, "ОХЛП Bayer 18.12.2024"),
    ("C06", "абиратерон", "Зитига + преднизон", 0.5, "Полный текст не получен"),
    ("C06", "энзалутамид", "Кстанди", 0.5, "Архивная инструкция"),
    ("C07", "олапариб", "Линпарза", 1.0, "ОХЛП AstraZeneca"),
    ("C07", "талазопариб", "Талценна + энзалутамид", 1.0, "ОХЛП Pfizer"),
]

# Исследования, добавленные радаром (identity); факты обогащаются из реестра командой `enrich`.
# trial_id, имя, [(реестр, id)], тип данных результатов (как у организаторов) - только где публикации проверены
RAD_TRIALS = [
    dict(trial_id="RAD-01", name="CAPItello-281", ids=[("ClinicalTrials.gov", "NCT04493853")], disease_state="mHSPC, PTEN-дефицитный",
         population="Впервые диагностированный PTEN-дефицитный mHSPC",
         experimental_arm="Капивасертиб + абиратерон + преднизон/преднизолон + АДТ",
         control_arm="Плацебо + абиратерон + преднизон/преднизолон + АДТ",
         progression_endpoint_type="rPFS", progression_result="33,2 против 25,7 мес; HR 0,81; p=0,034",
         os_result="Первичный анализ: HR 0,90 (95% ДИ 0,71–1,15), p=0,401; финальный анализ после 522 смертей",
         safety_result="НЯ степени ≥3: 67% против 40%; чаще сыпь, гипергликемия, диарея",
         context_limits="Только PTEN-дефицит по ИГХ (VENTANA PTEN SP218). Эффективность и безопасность - из вторичных источников (пресс-релиз, обзоры), сверить с публикацией",
         st=("AVAILABLE", "AVAILABLE", "NOT_EXTRACTED", "NOT_EXTRACTED", "AVAILABLE")),
    dict(trial_id="RAD-02", name="CHART (резвилутамид + АДТ против бикалутамид + АДТ)", ids=[("ClinicalTrials.gov", "NCT03520478")],
         disease_state="mHSPC, высокая опухолевая нагрузка", population="mHSPC с высокой опухолевой нагрузкой",
         experimental_arm="Резвилутамид + АДТ", control_arm="Бикалутамид + АДТ",
         context_limits="Основание условного одобрения NMPA 28.06.2022. Результаты по конечным точкам не извлечены. Запись в CT.gov не обновлялась с 2021",
         st=("NOT_EXTRACTED",) * 5),
    dict(trial_id="RAD-03", name="SHR3680 перед радикальной простатэктомией (неоадъювантная)", ids=[("ClinicalTrials.gov", "NCT05009290")],
         disease_state="Высокорисковый локализованный или местнораспространённый РПЖ, кандидаты на простатэктомию",
         population="Кандидаты на радикальную простатэктомию",
         experimental_arm="SHR3680 (резвилутамид)", control_arm="Плацебо",
         context_limits="ДРУГАЯ когорта, чем mHSPC. Остановка не относится к показанию mHSPC напрямую",
         st=("NOT_EXTRACTED",) * 5),
    dict(trial_id="RAD-04", name="MEVPRO-1", ids=[("ClinicalTrials.gov", "NCT06551324")],
         disease_state="mCRPC после абиратерона", population="mCRPC, ранее получавшие абиратерон",
         experimental_arm="Меврометостат + энзалутамид", control_arm="Доцетаксел или энзалутамид по выбору врача",
         progression_endpoint_type="rPFS",
         progression_result="Результата III фазы нет. I фаза (расширение дозы, N=81): 14,3 против 6,2 мес",
         context_limits="Результаты I фазы нельзя переносить на III", st=("NOT_EXTRACTED",) * 5),
    dict(trial_id="RAD-05", name="OMAHA-004 / MK-5684-004", ids=[("ClinicalTrials.gov", "NCT06136650"), ("jRCT", "jRCT2031240030")],
         disease_state="mCRPC после одного ARPI", population="mCRPC после одного ARPI",
         experimental_arm="Опевесостат + дексаметазон + флудрокортизон", control_arm="Смена ARPI (абиратерон или энзалутамид)",
         st=("NOT_EXTRACTED",) * 5),
    dict(trial_id="RAD-06", name="MK-5684-005 (японские пациенты)", ids=[("ClinicalTrials.gov", "NCT06104449"), ("jRCT", "jRCT2031230431")],
         disease_state="mCRPC", population="Японские пациенты с mCRPC",
         experimental_arm="Опевесостат + заместительная терапия", st=("NOT_EXTRACTED",) * 5),
    dict(trial_id="RAD-07", name="OMAHA-003 / MK-5684-003", ids=[("ClinicalTrials.gov", "NCT06136624"), ("jRCT", "jRCT2031240029")],
         disease_state="mCRPC после ARPI и таксана", population="mCRPC после ARPI и таксана",
         experimental_arm="Опевесостат", control_arm="Альтернативный ARPI", st=("NOT_EXTRACTED",) * 5),
    dict(trial_id="RAD-08", name="MEVPRO-2", ids=[("ClinicalTrials.gov", "NCT06629779")],
         disease_state="mCRPC", population="mCRPC", experimental_arm="Меврометостат + энзалутамид",
         st=("NOT_EXTRACTED",) * 5),
]

CANDIDATES = [  # id, drug, name, developer, mechanism, modality, cohort, rights_holder, rights_type, rights_note, ru_status, patent_note
    ("CAN-01", "капивасертиб", "Капивасертиб + абиратерон (Truqap)", "AstraZeneca", "Ингибитор AKT", "small_molecule", "C04",
     "AstraZeneca", "big_pharma", "Права у Big Pharma; лицензия для РФ маловероятна. Возможна оценка контрактного производства",
     "в РФ не сверено (проверить ГРЛС)", "Патентная защита в РФ/ЕАПВ не проверена"),
    ("CAN-02", "резвилутамид", "Резвилутамид (SHR3680)", "Jiangsu Hengrui", "ARPI", "small_molecule", "C03",
     "Hengrui; вне Китая - дочерняя Luzsana (США/ЕС/Япония)", "regional_unknown", "Территория РФ: статус прав неизвестен, запросить у правообладателя",
     "в РФ не зарегистрирован (проверить)", "Не проверено"),
    ("CAN-03", "меврометостат", "Меврометостат + энзалутамид", "Pfizer", "Ингибитор EZH2", "small_molecule", "C06",
     "Pfizer", "big_pharma", "Big Pharma", "нет", "Не проверено"),
    ("CAN-04", "опевесостат", "Опевесостат (MK-5684)", "Merck (MSD); исходно Orion", "Ингибитор CYP11A1", "small_molecule", "C06",
     "Merck/Orion", "big_pharma", "Big Pharma", "нет", "Не проверено"),
]
CANDIDATE_TRIALS = [("CAN-01", "RAD-01"), ("CAN-02", "RAD-02"), ("CAN-02", "RAD-03"), ("CAN-03", "RAD-04"), ("CAN-03", "RAD-08"),
                    ("CAN-04", "RAD-05"), ("CAN-04", "RAD-06"), ("CAN-04", "RAD-07")]

# События, которых нет в реестрах (новости, пресс-релизы): остаются verified=0 пока не сверены с первоисточником.
# candidate, trial, country, section, type, event_date, publish_date, description, source_key, url, effect, reason_class, is_estimate
EVENTS = [
    ("CAN-02", "RAD-02", "CN", "registration", "одобрение (условное)", "2022-06-28", "2022-06-28",
     "NMPA: условное одобрение резвилутамида при mHSPC высокой нагрузки + АДТ (H20220016)", "bioworld",
     "https://www.bioworld.com/articles/520593-chinas-nmpa-grants-nod-to-hengruis-ar-inhibitor-for-prostate-cancer", "up", None, 0),
    ("CAN-01", "RAD-01", "US", "registration", "одобрение", "2026-06-12", "2026-06-12",
     "FDA: капивасертиб + абиратерон + преднизон при PTEN-дефицитном mHSPC (авторизованный тест); одобрена сопутствующая диагностика VENTANA PTEN (SP218)",
     "az", "https://www.astrazeneca.com/media-centre/press-releases/2026/truqap-approved-in-us-for-prostate-cancer.html", "up", None, 0),
    ("CAN-01", "RAD-01", "EU", "registration", "подача заявки", None, None,
     "Заявка рассматривается в ЕС (дата подачи не установлена)", "az", None, "neutral", None, 0),
    ("CAN-03", "RAD-04", "US", "phase3", "перенос сроков считывания", "2026-11-03", "2026-11-03",
     "Pfizer: результаты MEVPRO-1 перенесены с Q4 2026 на Q1 2027 из-за темпа набора событий; MEVPRO-2 ожидается Q4 2027",
     "pfe", "https://allsci.com/news/earnings-call-insights/pfizer-earnings-q326-elrexfios-second-phase-iii/", "down", None, 0),
]

DATA_GAPS = [
    (None, "ГРЛС", "unavailable", "Статус РУ не сверен ни для одной строки справочника (ГРЛС недоступен при проверке организаторов)", "Сверить вручную по grls.rosminzdrav.ru"),
    (None, "Когорты РФ", "missing", "Нет численностей mHSPC, nmCRPC, mCRPC, молекулярных подгрупп и структуры терапии", "Запрос в регистр / оценка с допущениями"),
    (None, "Реестры Японии и Китая", "unavailable", "У jRCT и CDE нет стабильного публичного API: импорт только из выгрузки CSV/JSON; колонки адаптера не сверены с актуальным форматом", "Выгрузить результаты поиска и сверить COLUMN_MAPS"),
    ("CAN-01", "Патенты", "missing", "Патентная защита в РФ/ЕАПВ не проверена", "Поиск ФИПС и ЕАПВ по МНН и коду AZD5363"),
    ("CAN-01", "Цена и упаковка", "missing", "Нет российской цены и размера упаковки; в модели плейсхолдеры", "Выгрузка «Курсор» по аналогам, ЕИС, ГРЛС"),
    ("CAN-01", "Efficacy supplement FDA 2026-09-16", "missing", "Drugs@FDA показывает ещё одно одобрение efficacy-supplement (№6) от 16.09.2026; показание не установлено", "Прочитать письмо FDA и обновлённую инструкцию"),
    ("CAN-02", "Права вне Китая", "missing", "Права на территорию РФ и условия лицензирования неизвестны", "Запрос в Hengrui / Luzsana"),
    ("CAN-02", "Источники противоречат", "conflict", "AdisInsight описывает остановленное КИ как «поздний РПЖ»; реестр - неоадъювантное КИ при локализованном раке (NCT05009290)", "Использовать данные реестра; сообщить расхождение"),
]

# Модель РФ для CAN-01 (low / base / high). kind: fact | assumption
MODEL_PARAMS = [
    ("new_patients_year", None, 59405, None, "пациентов", "fact", "Каприн и соавт., 2025, табл. 51 (2024)", "Впервые взятые на учёт; не контингент 343 636"),
    ("share_m1_denovo", 0.11, 0.13, 0.16, "доля", "assumption", "ДОПУЩЕНИЕ: IV стадия = 18,1% опухолей, но включает N1M0", "Заменить данными регистра по TNM"),
    ("share_tested_pten", 0.15, 0.30, 0.50, "доля", "assumption", "ДОПУЩЕНИЕ", "Охват ИГХ PTEN; сопутствующий тест в РФ не подтверждён"),
    ("share_pten_deficient", 0.15, 0.20, 0.25, "доля", "assumption", "ДОПУЩЕНИЕ - сверить с публикацией CAPItello-281", "Доля PTEN-дефицита среди протестированных"),
    ("share_eligible", 0.70, 0.80, 0.90, "доля", "assumption", "ДОПУЩЕНИЕ", "ECOG, пригодность к абиратерону"),
    ("share_access", 0.30, 0.50, 0.70, "доля", "assumption", "ДОПУЩЕНИЕ", "Финансирование (ОМС/льгота/регион)"),
    ("share_prescribed", 0.20, 0.40, 0.60, "доля", "assumption", "ДОПУЩЕНИЕ", "Доля назначений кандидата среди подходящих"),
    ("median_months_on_therapy", 12, 24, 33, "мес", "assumption", "ДОПУЩЕНИЕ: ориентир - медиана rPFS 33,2 мес. (CAPItello-281); длительность терапии ≠ PFS", "Заменить кривой времени до отмены"),
    ("packs_per_month", 1, 1, 1, "упак./мес", "assumption", "ПЛЕЙСХОЛДЕР: размер упаковки и схему 4 дня/3 дня сверить по инструкции", "Обязательно уточнить"),
    ("net_price_per_pack_rub", 80000, 120000, 160000, "руб.", "assumption", "ПЛЕЙСХОЛДЕР: цены нет; ориентир - «Курсор» по аналогам", "Заменить реальной ценой"),
    ("launch_year", 2029, 2028, 2027, "год", "assumption", "ДОПУЩЕНИЕ", "Год выхода в РФ; сдвигает старт моделирования"),
    ("launch_month", 7, 7, 1, "месяц", "assumption", "ДОПУЩЕНИЕ", "Месяц старта продаж в год запуска"),
    ("model_year", 2029, 2029, 2029, "год", "assumption", "Календарный год, для которого считаем потребность", "Влияет на включение перешедших пациентов"),
    ("revenue_threshold_rub", 50_000_000, 50_000_000, 50_000_000, "руб.", "assumption", "ДОПУЩЕНИЕ: порог выручки, ниже которого проект не рассматривается", "Определить совместно с заказчиком"),
]
