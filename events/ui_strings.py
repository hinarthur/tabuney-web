"""
前台活動頁的 UI 文案（{% t %} 的 key）。由 seed_event_translations 寫進 Translation 表，
只補缺的 key，已在後台編輯過的值不會被覆蓋。
"""

# key: {lang: value}
STRINGS = {
    "events.nav.events": {
        "en": "Events", "zh": "活動", "ja": "イベント",
        "de": "Events", "fr": "Événements", "es": "Eventos",
    },
    "events.title": {
        "en": "Board Game Events", "zh": "桌遊活動月曆", "ja": "ボードゲームイベント",
        "de": "Brettspiel-Events", "fr": "Événements jeux de société", "es": "Eventos de juegos de mesa",
    },
    "events.meta.description": {
        "en": "Board game conventions, tournaments, design contests, crowdfunding campaigns and new releases, on one calendar.",
        "zh": "桌遊展會、比賽、設計大賽、募資與新品發售，集中在同一個月曆。",
        "ja": "ボードゲームの展示会、大会、デザインコンテスト、クラウドファンディング、新作発売をひとつのカレンダーに。",
        "de": "Brettspielmessen, Turniere, Autorenwettbewerbe, Crowdfunding-Kampagnen und Neuerscheinungen in einem Kalender.",
        "fr": "Salons, tournois, concours d'auteurs, campagnes de financement participatif et sorties de jeux de société, réunis dans un seul calendrier.",
        "es": "Ferias, torneos, concursos de diseño, campañas de micromecenazgo y lanzamientos de juegos de mesa en un solo calendario.",
    },
    "events.nav.prev": {"en": "Previous month", "zh": "上個月", "ja": "前の月", "de": "Vorheriger Monat", "fr": "Mois précédent", "es": "Mes anterior"},
    "events.nav.next": {"en": "Next month", "zh": "下個月", "ja": "次の月", "de": "Nächster Monat", "fr": "Mois suivant", "es": "Mes siguiente"},
    "events.nav.today": {"en": "Today", "zh": "今天", "ja": "今日", "de": "Heute", "fr": "Aujourd'hui", "es": "Hoy"},
    "events.view.grid": {"en": "Calendar", "zh": "月曆", "ja": "カレンダー", "de": "Kalender", "fr": "Calendrier", "es": "Calendario"},
    "events.view.list": {"en": "List", "zh": "清單", "ja": "リスト", "de": "Liste", "fr": "Liste", "es": "Lista"},
    "events.filter.all": {"en": "All", "zh": "全部", "ja": "すべて", "de": "Alle", "fr": "Tous", "es": "Todos"},
    "events.nav.upcoming": {"en": "Upcoming", "zh": "即將到來", "ja": "今後の予定", "de": "Demnächst", "fr": "À venir", "es": "Próximos"},
    "events.upcoming.title": {
        "en": "Upcoming Board Game Events", "zh": "即將到來的桌遊活動", "ja": "今後のボードゲームイベント",
        "de": "Kommende Brettspiel-Events", "fr": "Prochains événements jeux de société", "es": "Próximos eventos de juegos de mesa",
    },
    "events.upcoming.description": {
        "en": "What's coming up next: conventions, tournaments, contest deadlines, crowdfunding campaigns and releases.",
        "zh": "接下來的桌遊展會、比賽與徵件截止日、募資與新品發售。",
        "ja": "これから開催・発売されるボードゲームの展示会、大会、コンテスト締切、クラウドファンディング、新作情報。",
        "de": "Was als Nächstes ansteht: Messen, Turniere, Einsendeschlüsse, Crowdfunding-Kampagnen und Neuerscheinungen.",
        "fr": "Ce qui arrive : salons, tournois, dates limites de concours, campagnes de financement participatif et sorties.",
        "es": "Lo que viene: ferias, torneos, fechas límite de concursos, campañas de micromecenazgo y lanzamientos.",
    },
    "events.upcoming.ongoing": {"en": "Happening now", "zh": "進行中", "ja": "開催中", "de": "Läuft gerade", "fr": "En cours", "es": "En curso"},
    "events.upcoming.more": {"en": "Show later events", "zh": "顯示更晚的活動", "ja": "さらに先の予定を表示", "de": "Spätere Events anzeigen", "fr": "Afficher les événements suivants", "es": "Mostrar eventos posteriores"},
    "events.upcoming.empty": {
        "en": "No upcoming events.", "zh": "目前沒有即將到來的活動。", "ja": "今後の予定はありません。",
        "de": "Keine kommenden Events.", "fr": "Aucun événement à venir.", "es": "No hay próximos eventos.",
    },
    "events.empty": {
        "en": "No events this month.", "zh": "這個月沒有活動。", "ja": "今月のイベントはありません。",
        "de": "Diesen Monat keine Events.", "fr": "Aucun événement ce mois-ci.", "es": "No hay eventos este mes.",
    },
    "events.undated.title": {
        "en": "Date to be confirmed", "zh": "日期未定", "ja": "日程未定",
        "de": "Datum noch offen", "fr": "Date à confirmer", "es": "Fecha por confirmar",
    },
    "events.online": {"en": "Online", "zh": "線上", "ja": "オンライン", "de": "Online", "fr": "En ligne", "es": "En línea"},

    "events.detail.back": {"en": "Back to calendar", "zh": "回到月曆", "ja": "カレンダーに戻る", "de": "Zurück zum Kalender", "fr": "Retour au calendrier", "es": "Volver al calendario"},
    "events.detail.back_upcoming": {"en": "Back to upcoming events", "zh": "回到即將到來", "ja": "今後の予定に戻る", "de": "Zurück zu den kommenden Events", "fr": "Retour aux événements à venir", "es": "Volver a próximos eventos"},
    "events.detail.series": {"en": "Series", "zh": "系列", "ja": "シリーズ", "de": "Reihe", "fr": "Série", "es": "Serie"},
    "events.detail.date": {"en": "Date", "zh": "日期", "ja": "日程", "de": "Datum", "fr": "Date", "es": "Fecha"},
    "events.detail.location": {"en": "Location", "zh": "地點", "ja": "場所", "de": "Ort", "fr": "Lieu", "es": "Lugar"},
    "events.detail.website": {"en": "Website", "zh": "官網", "ja": "公式サイト", "de": "Website", "fr": "Site web", "es": "Sitio web"},
    "events.detail.milestones": {"en": "Key dates", "zh": "重要日期", "ja": "主な日程", "de": "Wichtige Termine", "fr": "Dates clés", "es": "Fechas clave"},
    "events.detail.games": {"en": "Games", "zh": "相關遊戲", "ja": "関連ゲーム", "de": "Spiele", "fr": "Jeux", "es": "Juegos"},
    "events.detail.entities": {"en": "Organizers & companies", "zh": "主辦與參與公司", "ja": "主催・関連企業", "de": "Veranstalter & Firmen", "fr": "Organisateurs et sociétés", "es": "Organizadores y empresas"},

    "events.type.contest": {"en": "Contest", "zh": "比賽", "ja": "コンテスト・大会", "de": "Wettbewerb", "fr": "Concours", "es": "Concurso"},
    "events.type.training": {"en": "Training", "zh": "培訓", "ja": "研修", "de": "Weiterbildung", "fr": "Formation", "es": "Formación"},
    "events.type.product": {"en": "Products", "zh": "產品", "ja": "製品", "de": "Produkte", "fr": "Produits", "es": "Productos"},

    "events.subtype.design_contest": {"en": "Design contest", "zh": "設計比賽", "ja": "デザインコンテスト", "de": "Autorenwettbewerb", "fr": "Concours d'auteurs", "es": "Concurso de diseño"},
    "events.subtype.tournament": {"en": "Tournament", "zh": "遊戲比賽", "ja": "大会", "de": "Turnier", "fr": "Tournoi", "es": "Torneo"},
    "events.subtype.course": {"en": "Course", "zh": "課程", "ja": "講座", "de": "Kurs", "fr": "Cours", "es": "Curso"},
    "events.subtype.workshop": {"en": "Workshop", "zh": "工作坊", "ja": "ワークショップ", "de": "Workshop", "fr": "Atelier", "es": "Taller"},
    "events.subtype.release": {"en": "Release", "zh": "發售", "ja": "発売", "de": "Erscheinung", "fr": "Sortie", "es": "Lanzamiento"},
    "events.subtype.crowdfunding": {"en": "Crowdfunding", "zh": "募資", "ja": "クラウドファンディング", "de": "Crowdfunding", "fr": "Financement participatif", "es": "Micromecenazgo"},
    "events.subtype.certificate": {"en": "Certificate", "zh": "證書", "ja": "資格・認定", "de": "Zertifikat", "fr": "Certificat", "es": "Certificado"},
    "events.subtype.warehouse_sale": {"en": "Warehouse sale", "zh": "倉庫特賣", "ja": "倉庫セール", "de": "Lagerverkauf", "fr": "Vente d'entrepôt", "es": "Venta de almacén"},
    "events.type.convention": {"en": "Convention", "zh": "展會", "ja": "展示会", "de": "Messe", "fr": "Salon", "es": "Feria"},
    "events.type.award": {"en": "Award", "zh": "獎項", "ja": "アワード", "de": "Preis", "fr": "Prix", "es": "Premio"},
    "events.type.other": {"en": "Other", "zh": "其他", "ja": "その他", "de": "Sonstiges", "fr": "Autre", "es": "Otro"},

    "events.status.scheduled": {"en": "Scheduled", "zh": "如期舉行", "ja": "予定通り", "de": "Geplant", "fr": "Prévu", "es": "Programado"},
    "events.status.tentative": {"en": "Tentative", "zh": "未確定", "ja": "未確定", "de": "Vorläufig", "fr": "Provisoire", "es": "Provisional"},
    "events.status.postponed": {"en": "Postponed", "zh": "延期", "ja": "延期", "de": "Verschoben", "fr": "Reporté", "es": "Aplazado"},
    "events.status.cancelled": {"en": "Cancelled", "zh": "已取消", "ja": "中止", "de": "Abgesagt", "fr": "Annulé", "es": "Cancelado"},

    "events.milestone.registration_open": {"en": "Registration opens", "zh": "開放報名", "ja": "受付開始", "de": "Anmeldestart", "fr": "Ouverture des inscriptions", "es": "Apertura de inscripciones"},
    "events.milestone.registration_close": {"en": "Registration closes", "zh": "報名截止", "ja": "受付締切", "de": "Anmeldeschluss", "fr": "Clôture des inscriptions", "es": "Cierre de inscripciones"},
    "events.milestone.submission_deadline": {"en": "Submission deadline", "zh": "作品提交截止", "ja": "作品提出締切", "de": "Einsendeschluss", "fr": "Date limite d'envoi", "es": "Fecha límite de envío"},
    "events.milestone.early_bird_deadline": {"en": "Early bird ends", "zh": "早鳥截止", "ja": "早割締切", "de": "Frühbucher-Ende", "fr": "Fin du tarif early bird", "es": "Fin de precio anticipado"},
    "events.milestone.judging": {"en": "Judging", "zh": "評審", "ja": "審査", "de": "Jurierung", "fr": "Délibération", "es": "Evaluación"},
    "events.milestone.finalists_announced": {"en": "Finalists announced", "zh": "入圍公布", "ja": "ノミネート発表", "de": "Finalisten bekannt", "fr": "Annonce des finalistes", "es": "Anuncio de finalistas"},
    "events.milestone.results_announced": {"en": "Results announced", "zh": "結果公布", "ja": "結果発表", "de": "Ergebnisse", "fr": "Annonce des résultats", "es": "Anuncio de resultados"},
    "events.milestone.preorder_open": {"en": "Pre-orders open", "zh": "開放預購", "ja": "予約開始", "de": "Vorbestellung", "fr": "Ouverture des précommandes", "es": "Apertura de reservas"},
    "events.milestone.release": {"en": "Release", "zh": "發售", "ja": "発売", "de": "Erscheinung", "fr": "Sortie", "es": "Lanzamiento"},
    "events.milestone.campaign_launch": {"en": "Campaign launch", "zh": "募資開始", "ja": "キャンペーン開始", "de": "Kampagnenstart", "fr": "Lancement de la campagne", "es": "Inicio de la campaña"},
    "events.milestone.campaign_end": {"en": "Campaign ends", "zh": "募資結束", "ja": "キャンペーン終了", "de": "Kampagnenende", "fr": "Fin de la campagne", "es": "Fin de la campaña"},
    "events.milestone.other": {"en": "Other", "zh": "其他", "ja": "その他", "de": "Sonstiges", "fr": "Autre", "es": "Otro"},

    "events.game_role.release": {"en": "Release", "zh": "發售", "ja": "発売", "de": "Erscheinung", "fr": "Sortie", "es": "Lanzamiento"},
    "events.game_role.preview": {"en": "Preview", "zh": "首次展出", "ja": "初出展", "de": "Vorschau", "fr": "Avant-première", "es": "Avance"},
    "events.game_role.tournament_title": {"en": "Tournament game", "zh": "比賽項目", "ja": "大会タイトル", "de": "Turnierspiel", "fr": "Jeu du tournoi", "es": "Juego del torneo"},
    "events.game_role.award_nominee": {"en": "Nominee", "zh": "入圍", "ja": "ノミネート", "de": "Nominiert", "fr": "Nommé", "es": "Nominado"},
    "events.game_role.award_winner": {"en": "Winner", "zh": "得獎", "ja": "受賞", "de": "Gewinner", "fr": "Lauréat", "es": "Ganador"},

    "events.entity_role.organizer": {"en": "Organizer", "zh": "主辦", "ja": "主催", "de": "Veranstalter", "fr": "Organisateur", "es": "Organizador"},
    "events.entity_role.exhibitor": {"en": "Exhibitor", "zh": "參展", "ja": "出展", "de": "Aussteller", "fr": "Exposant", "es": "Expositor"},
    "events.entity_role.sponsor": {"en": "Sponsor", "zh": "贊助", "ja": "協賛", "de": "Sponsor", "fr": "Sponsor", "es": "Patrocinador"},
    "events.entity_role.publisher": {"en": "Publisher", "zh": "發行", "ja": "出版社", "de": "Verlag", "fr": "Éditeur", "es": "Editorial"},
}
