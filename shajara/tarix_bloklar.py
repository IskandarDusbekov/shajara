"""The first set of history blocks for «Avlodlar tarixi» (see avlod.py).

They are loaded into the database (TarixBlok) once, by the migration and by
`manage.py seed_tarix`; after that the admin panel is where they are edited,
and a block already in the database is never overwritten from here.

A block counts as checked when it has at least two sources and a name in
«verified_by». Every block below was checked against the sources in
MANBALAR (2026-12-18, web search); where sources disagreed the text was
softened («manbalarga ko'ra 14–15 nafar») rather than picking one figure.
The admin panel (Boshqaruv → Avlodlar tarixi → Bloklar) is where a block
is corrected after that.

Slots a sentence may use (avlod.fill() puts the values in):
    {ism}     the person's first name          {yosh}  «38» or «taxminan 33–43»
    {joyda}   «Urgut tumanida», «ona yurtida»  {yil}   the event's first year
A suffix after a name goes as {ism+ga}: the code writes «Karimboyga»,
«Ishoqqa», «Ko'chakka».

Age keys of «variants» (avlod.age_key picks one, then falls back):
    unborn, 0-6, 7-17, 18-45_m, 18-45_f, 18-45, 46-65, 66+, any
"""

VOQEALAR = [
    {
        "key": "rossiya-bosqini",
        "weight": 3,
        "title": "Rossiya imperiyasining bosqini",
        "years": (1865, 1876),
        "text": "1865-yilda Rossiya qo'shinlari Toshkentni egalladi, 1868-yilda Samarqand bosib olindi, "
                "1876-yilda esa Qo'qon xonligi tugatildi. O'lka «Turkiston general-gubernatorligi» deb "
                "atalib, imperiya tarkibiga kirdi; Buxoro amirligi va Xiva xonligi uning qaramog'ida qoldi.",
        "variants": {
            "0-6": ["{ism} hali go'dak edi — u ulg'aygan dunyo endi boshqa hukmdorlar qo'lida edi."],
            "7-17": ["{ism} bu yillarda {yosh} yoshda edi va kattalarning xavotirli suhbatlarini eshitib ulg'aydi."],
            "18-45": ["{ism} bu o'zgarishlarni {yosh} yoshida, o'z ko'zi bilan ko'rgan avlod vakili edi."],
            "46-65": ["{ism} o'shanda {yosh} yoshda edi: u xonlik davrini ham, yangi tuzumni ham ko'rdi."],
            "66+": ["{ism} bu voqealarda {yosh} yoshli keksa edi — bir umr ko'rgan tartib uning ko'z oldida o'zgardi."],
        },
    },
    {
        "key": "temir-yol-1888",
        "title": "Temir yo'l Samarqandga yetdi",
        "years": (1888, 1888),
        "region": "samarqand",
        "text": "1888-yilda Kaspiyorti temir yo'li Samarqandga yetib keldi. Endi bir oylik karvon yo'li bir "
                "necha kunga qisqardi, shaharga yangi mollar, yangi odamlar va yangi kasblar kirib keldi.",
        "variants": {
            "7-17": ["{ism} {yosh} yoshda edi — «o't arava»ni ilk bor ko'rgan bolalar orasida u ham bo'lgan bo'lishi mumkin."],
            "18-45": ["{ism} bu yili {yosh} yoshda edi. Temir yo'l bozorlarni, narxlarni va mehnat yo'llarini o'zgartirdi."],
            "46-65": ["{ism} {yosh} yoshida karvon davri tugab, poyezd davri boshlanganini ko'rdi."],
            "66+": ["{ism} {yosh} yoshida bir umr karvon yo'lini bilgan holda temir yo'lni ham ko'rdi."],
        },
    },
    {
        "key": "andijon-1898",
        "title": "Andijon qo'zg'oloni",
        "years": (1898, 1898),
        "text": "1898-yil may oyida Dukchi eshon boshchiligida Andijonda mustamlaka hokimiyatiga qarshi "
                "qo'zg'olon ko'tarildi. U shafqatsiz bostirildi, qatnashchilar qattiq jazolandi.",
        "variants": {
            "7-17": ["{ism} bu yili {yosh} yoshda edi — bu voqea haqidagi gaplar butun vodiy bo'ylab tarqaldi."],
            "18-45": ["{ism} {yosh} yoshda edi. Qo'zg'olondan keyin butun o'lkada nazorat kuchaydi."],
            "46-65": ["{ism} {yosh} yoshida bu og'ir voqeaning xabarini eshitgan avlod vakili edi."],
            "66+": ["{ism} {yosh} yoshda edi va bu xabarni keksalik chog'ida eshitdi."],
        },
    },
    {
        "key": "jadidlar",
        "title": "Jadidlar va yangi maktablar",
        "years": (1900, 1917),
        "text": "XX asr boshida jadidlar — Mahmudxo'ja Behbudiy, Munavvar qori, Abdulla Avloniy va boshqalar — "
                "«usuli jadid» maktablarini ochdi, gazeta va kitoblar chiqardi. Behbudiyning «Padarkush» "
                "dramasi 1914-yil yanvarida Samarqandda sahnaga qo'yildi: u ilmsizlik qanday fojiaga olib kelishini ko'rsatardi.",
        "variants": {
            "7-17": ["{ism} bu yillarda maktab yoshida edi: o'sha davr bolalari orasida eski maktabda ham, "
                     "yangi usuldagi maktabda ham o'qiganlar bor edi."],
            "18-45": ["{ism} bu yillarda {yosh} yoshda edi — yoshlar gazeta o'qib, «ilm — najot» degan so'zlarni "
                      "ilk bor eshitayotgan davr."],
            "46-65": ["{ism} {yosh} yoshida eski va yangi maktab haqidagi bahslarga guvoh bo'ldi."],
            "66+": ["{ism} bu davrda keksa yoshda edi va o'z farzandlari, nevaralari yangi zamonga qanday "
                    "kirib borayotganini kuzatdi."],
        },
    },
    {
        "key": "birinchi-jahon",
        "title": "Birinchi jahon urushi",
        "years": (1914, 1918),
        "text": "1914–1918-yillarda Birinchi jahon urushi bo'ldi. Turkistonning o'zida jang bo'lmagan bo'lsa-da, "
                "soliqlar oshdi, paxta, chorva va oziq-ovqat front uchun yig'ib olindi, narxlar ko'tarildi.",
        "variants": {
            "0-6": ["{ism} go'dak edi; oilaning tirikchiligi bu yillarda tobora og'irlashdi."],
            "7-17": ["{ism} {yosh} yoshda edi — qimmatchilik va tanqislik bolalikning bir qismiga aylandi."],
            "18-45": ["{ism} {yosh} yoshda edi: oilani boqish bu yillarda oson emas edi."],
            "46-65": ["{ism} {yosh} yoshida oila boshlig'i sifatida qimmatchilik yillarini boshdan o'tkazdi."],
            "66+": ["{ism} bu yillarda {yosh} yoshda edi."],
        },
    },
    {
        "key": "mardikorlik-1916",
        "weight": 3,
        "title": "Mardikorlik farmoni va Jizzax qo'zg'oloni",
        "years": (1916, 1916),
        "text": "1916-yil 25-iyunda podsho farmoni chiqdi: Turkistondan 19 yoshdan 43 yoshgacha bo'lgan erkaklar "
                "front orti ishlariga — «mardikorlikka» olinadigan bo'ldi. Bunga javoban o'lkaning ko'p joyida, "
                "ayniqsa Jizzaxda qo'zg'olon ko'tarildi va u qattiq bostirildi.",
        "variants": {
            "unborn": ["{ism} hali tug'ilmagan edi, ammo bu yil uning oilasi uchun ham tashvishli bo'lgan bo'lishi mumkin."],
            "0-6": ["{ism} {yosh} yoshli go'dak edi; oiladagi kattalar uchun bu yil xavotir yili bo'ldi."],
            "7-17": ["{ism} {yosh} yoshda edi — qishloqdagi akalar va otalar ro'yxatga olinayotganini ko'rgan bo'lishi mumkin."],
            "18-45_m": ["{ism} bu yili {yosh} yoshda edi — farmon aynan uning tengdoshlariga tegishli edi.",
                        "Farmon chiqqanida {ism} {yosh} yoshda edi, ya'ni mardikorlikka olinadigan yoshda edi."],
            "18-45_f": ["{ism} {yosh} yoshda edi. Ko'p xonadonlarda erkaklar olib ketilgach, ro'zg'or ayollar zimmasida qoldi."],
            "46-65": ["{ism} {yosh} yoshda edi va o'g'il-nevaralari taqdiri uchun qayg'urgan avlod vakili edi."],
            "66+": ["{ism} {yosh} yoshli keksa sifatida bu notinch yilni ko'rdi."],
        },
    },
    {
        "key": "inqilob-1917",
        "weight": 3,
        "title": "Inqilob, Turkiston muxtoriyati va ocharchilik",
        "years": (1917, 1918),
        "text": "1917-yilda Rossiyada inqilob bo'ldi. Noyabrda Qo'qonda Turkiston muxtoriyati e'lon qilindi, "
                "biroq 1918-yil fevralida u qurol kuchi bilan tugatildi. Shu yillarda o'lkada og'ir ocharchilik "
                "bo'lib, ko'plab odamlar halok bo'ldi.",
        "variants": {
            "unborn": ["{ism} hali tug'ilmagan edi — ota-onasi esa bu ocharchilik yillaridan omon o'tgan avlod edi."],
            "0-6": ["{ism} bu yillarda go'dak edi. O'sha ocharchilikdan omon qolgan har bir bola — oilaning katta baxti edi."],
            "7-17": ["{ism} {yosh} yoshda edi — non topish butun oilaning eng katta tashvishiga aylangan yillar."],
            "18-45": ["{ism} {yosh} yoshda edi va oilani ocharchilik yillaridan olib o'tish yukini ko'targan avlodga mansub edi."],
            "46-65": ["{ism} {yosh} yoshida ro'zg'orni ochlik yillaridan olib o'tishga harakat qildi."],
            "66+": ["{ism} {yosh} yoshida bu og'ir yillarni ko'rdi."],
        },
    },
    {
        "key": "notinch-yillar",
        "title": "Notinch yillar",
        "years": (1918, 1924),
        "text": "1918-yildan keyingi bir necha yil o'lkada qurolli to'qnashuvlar davom etdi. Yangi hokimiyatga qarshi "
                "kurash, talon-taroj va beqarorlik ko'p qishloqlarda hayotni izdan chiqardi.",
        "variants": {
            "0-6": ["{ism} bu yillarda go'dak edi."],
            "7-17": ["{ism} {yosh} yoshda edi — bolaligi notinch zamonga to'g'ri keldi."],
            "18-45": ["{ism} {yosh} yoshda edi; bu yillarda oilani asrash har kunlik g'amga aylandi."],
            "46-65": ["{ism} {yosh} yoshda edi."],
            "66+": ["{ism} {yosh} yoshida bu notinch yillarni ham ko'rdi."],
        },
    },
    {
        "key": "buxoro-xiva-1920",
        "title": "Buxoro amirligi va Xiva xonligining tugatilishi",
        "years": (1920, 1920),
        "text": "1920-yilda Xiva xonligi (fevral) va Buxoro amirligi (sentabr) tugatildi; ularning o'rnida Xorazm va "
                "Buxoro xalq sovet respublikalari tuzildi. Asrlar davom etgan davlatchilik shakli shu bilan yakunlandi.",
        "variants": {
            "7-17": ["{ism} bu yili {yosh} yoshda edi."],
            "18-45": ["{ism} {yosh} yoshida amirlik va xonlik zamonining oxirini ko'rdi."],
            "46-65": ["{ism} {yosh} yoshda edi va umrining katta qismini eski tuzumda o'tkazgan edi."],
            "66+": ["{ism} {yosh} yoshida yana bir davr tugaganiga guvoh bo'ldi."],
        },
    },
    {
        "key": "ozssr-1924",
        "title": "O'zbekiston SSR tuzildi",
        "years": (1924, 1930),
        "text": "1924-yilda milliy-hududiy chegaralash o'tkazilib, O'zbekiston SSR tuzildi. 1925–1930-yillarda "
                "uning poytaxti Samarqand bo'ldi, 1930-yilda poytaxt Toshkentga ko'chirildi.",
        "variants": {
            "0-6": ["{ism} bu yillarda go'dak edi — u «O'zbekiston» degan nom bilan ulg'aygan ilk avlodlardan edi."],
            "7-17": ["{ism} {yosh} yoshda edi; uning maktab yillari yangi respublika bilan birga boshlandi."],
            "18-45": ["{ism} {yosh} yoshda edi."],
            "46-65": ["{ism} {yosh} yoshda edi."],
            "66+": ["{ism} {yosh} yoshida yangi chegaralar va yangi nomlarni ko'rdi."],
        },
    },
    {
        "key": "hujum-1927",
        "title": "«Hujum»",
        "years": (1927, 1929),
        "text": "1927-yil 8-martdan boshlab «Hujum» deb atalgan harakat boshlandi: ayollar paranji tashlashga "
                "undaldi, qizlar maktabga jalb qilindi. Harakat zo'rlik bilan olib borilgani uchun ko'p "
                "oilalarda og'ir to'qnashuvlarga sabab bo'ldi.",
        "variants": {
            "0-6": ["{ism} bu yillarda go'dak edi."],
            "7-17": ["{ism} {yosh} yoshda edi — maktabga borish yoki bormaslik ko'p qizlar uchun aynan shu yillarda hal bo'ldi."],
            "18-45_f": ["{ism} {yosh} yoshda edi. «Hujum» aynan uning tengdoshlari hayotini o'zgartirgan harakat edi."],
            "18-45_m": ["{ism} {yosh} yoshda edi va oilasida bu o'zgarishlarni qanday qabul qilishni hal qilishi kerak edi."],
            "46-65": ["{ism} {yosh} yoshda edi — eski odatlar bilan yangi talablar orasidagi kurashni ko'rgan avlod."],
            "66+": ["{ism} {yosh} yoshida bu katta o'zgarishni ko'rdi."],
        },
    },
    {
        "key": "yozuv-almashinuvi",
        "title": "Yozuv ikki marta almashdi",
        "years": (1929, 1940),
        "text": "1928–1929-yillarda arab yozuvi o'rniga lotin yozuvi joriy qilindi, 1940-yilda esa u kirill yozuviga "
                "almashtirildi. O'n ikki yil ichida yozuv ikki marta o'zgardi: o'sha davrda bir alifboda savod "
                "chiqarib, keyin boshqasini qaytadan o'rganganlar ko'p bo'lgan.",
        "variants": {
            "7-17": ["{ism} maktab yoshida edi: u o'qish-yozishni bir alifboda boshlab, boshqasida davom ettirgan avloddan."],
            "18-45": ["{ism} {yosh} yoshda edi — kecha o'rgangan yozuvi ertaga eskirib qolgan avlod vakili."],
            "46-65": ["{ism} {yosh} yoshda edi va eski kitoblarni o'qiy oladigan oxirgi avloddan edi."],
            "66+": ["{ism} uchun arab yozuvidagi kitoblar bir umrlik hamroh edi."],
            "0-6": ["{ism} go'dak edi — u o'qish-yozishni yangi alifboda o'rgangan."],
        },
    },
    {
        "key": "kolxozlashtirish",
        "weight": 3,
        "title": "Kolxozlashtirish va «quloq»lar surguni",
        "years": (1929, 1933),
        "text": "1930-yillar boshida yerlar, chorva va asbob-uskunalar kolxozlarga birlashtirildi. «Quloq» deb e'lon "
                "qilingan ko'plab dehqon oilalari mol-mulkidan ajratilib, Ukraina, Shimoliy Kavkaz, Qozog'iston "
                "kabi uzoq joylarga va respublikaning cho'l tumanlariga surgun qilindi.",
        "variants": {
            "unborn": ["{ism} hali tug'ilmagan edi; ota-onasi esa yer kolxozga o'tgan yillarni boshdan kechirgan."],
            "0-6": ["{ism} go'dak edi — u kolxoz hayotini bolaligidan bilgan avlod vakili bo'ldi."],
            "7-17": ["{ism} {yosh} yoshda edi va oiladagi yer-suv taqdiri qanday hal bo'lganini ko'rib ulg'aydi."],
            "18-45": ["{ism} {yosh} yoshda edi: ko'plab tengdoshlari kabi u ham kolxoz a'zosiga aylangan bo'lishi mumkin."],
            "46-65": ["{ism} {yosh} yoshida bir umr mehnat qilgan yeri, ehtimol, umumiy mulkka aylandi."],
            "66+": ["{ism} {yosh} yoshida eski xo'jalik tartibining tugashini ko'rdi."],
        },
    },
    {
        "key": "qatagon-1937",
        "weight": 3,
        "title": "Qatag'on yillari",
        "years": (1937, 1938),
        "text": "1937–1938-yillarda ommaviy qatag'on bo'ldi: minglab odamlar «xalq dushmani» deb qamaldi yoki otildi. "
                "1938-yil 4-oktabrda Abdulla Qodiriy, Cho'lpon va Abdurauf Fitrat ham otib tashlandi. "
                "Ko'p oilalar bu yillar haqida uzoq vaqt gapirishdan qo'rqib yashadi.",
        "variants": {
            "0-6": ["{ism} go'dak edi — bu yillarning qo'rquvi haqida keyinroq, kattalarning shivir-shiviridan bildi."],
            "7-17": ["{ism} {yosh} yoshda edi."],
            "18-45": ["{ism} {yosh} yoshda edi; bu yillarda ortiqcha so'z aytmaslik oiladagi yozilmagan qoidaga aylandi."],
            "46-65": ["{ism} {yosh} yoshda edi."],
            "66+": ["{ism} {yosh} yoshida bu og'ir yillarni ko'rdi."],
        },
    },
    {
        "key": "fargona-kanali-1939",
        "weight": 3,
        "title": "Katta Farg'ona kanali",
        "years": (1939, 1939),
        "region": "fargona_vodiysi",
        "text": "1939-yil yozining oxirida Katta Farg'ona kanali qazildi. Uzunligi 270 kilometrga yaqin kanalni "
                "160 mingga yaqin odam 45 kun ichida, asosan ketmon va zambil bilan qazib bitkazdi.",
        "variants": {
            "7-17": ["{ism} {yosh} yoshda edi — o'sha yozda qishloqlardan katta-kichik kanal qurilishiga chiqqan edi."],
            "18-45": ["{ism} bu yili {yosh} yoshda edi — kanal qurilishiga safarbar qilingan yoshdagilar orasida edi.",
                      "Kanal qazilgan yozda {ism} {yosh} yoshda edi; vodiyning o'sha yoshdagi ko'p kishilari ketmon olib chiqqan edi."],
            "46-65": ["{ism} {yosh} yoshda edi va bu ulkan qurilish haqida farzandlaridan eshitgan bo'lishi mumkin."],
            "66+": ["{ism} {yosh} yoshida yerga yangi suv kelganini ko'rdi."],
        },
    },
    {
        "key": "ikkinchi-jahon",
        "weight": 3,
        "title": "Ikkinchi jahon urushi",
        "years": (1941, 1945),
        "text": "1941–1945-yillarda Ikkinchi jahon urushi bo'ldi. O'zbekistondan bir yarim milliondan ortiq kishi "
                "(Mudofaa vazirligining keyingi hisobiga ko'ra qariyb 2 million) frontga ketdi, ularning juda ko'pi qaytmadi. Front ortida ayollar, bolalar va keksalar dala va "
                "zavodlarda ishladi; respublikaga yuz minglab evakuatsiya qilinganlar, jumladan yetim bolalar "
                "kelib, o'zbek xonadonlarida boshpana topdi. Toshkentlik temirchi Shoahmad Shomahmudov va "
                "uning rafiqasi Bahri opa turli millatdagi yetimlarni farzand qilib olgan — manbalarga ko'ra 14–15 nafar.",
        "variants": {
            "unborn": ["{ism} hali tug'ilmagan edi — ota-onasi esa urush yillarini boshdan kechirgan avlod edi."],
            "0-6": ["{ism} {yosh} yoshda edi — urush yillarining non navbatlari va kutish qo'shiqlari bolalik xotirasiga aylandi."],
            "7-17": ["{ism} {yosh} yoshda edi: o'sha yillarda uning tengdoshlari maktabdan keyin dalada ishlagan, "
                     "katta yoshdagilarning o'rnini bosgan.",
                     "Urush boshlanganida {ism} {yosh} yoshda edi — frontga ketgan kattalarning ishini bolalar o'z bo'yniga olgan yillar."],
            "18-45_m": ["Urush boshlanganida {ism} {yosh} yoshda edi — bu frontga chaqirilgan yosh edi.",
                        "{ism} {yosh} yoshda edi. Uning tengdoshlarining ko'pchiligi frontga ketdi; oilada bu yillar haqida "
                        "nimadir eslanadimi — so'rab qoling."],
            "18-45_f": ["{ism} {yosh} yoshda edi — front orti yuki aynan uning tengdoshlari zimmasiga tushdi: dala, ferma, "
                        "zavod va kutish.",
                        "Urush yillarida {ism} {yosh} yoshda edi. O'sha yillarda ayollar ham dala, ham ro'zg'orni bir o'zi tortgan."],
            "46-65": ["{ism} {yosh} yoshda edi va urush yillarida oila boshlig'i sifatida farzandlarini kutdi."],
            "66+": ["{ism} {yosh} yoshida bu urushni ko'rdi."],
        },
    },
    {
        "key": "tiklanish-1950",
        "title": "Urushdan keyingi tiklanish va Mirzacho'l",
        "years": (1946, 1960),
        "text": "Urushdan keyingi yillar tiklanish bilan o'tdi. 1950-yillarning ikkinchi yarmidan Mirzacho'l "
                "(«Och dala») o'zlashtirila boshladi: kanallar qazildi, yangi sovxozlar va shaharchalar "
                "qurildi, turli viloyatlardan oilalar u yerga ko'chib bordi.",
        "variants": {
            "0-6": ["{ism} urushdan keyingi avlod farzandi edi."],
            "7-17": ["{ism} {yosh} yoshda edi — maktab va dala ishlari orasida ulg'aygan avlod."],
            "18-45": ["{ism} bu yillarda {yosh} yoshda edi va tiklanish yillarining mehnatkash avlodiga mansub edi."],
            "46-65": ["{ism} {yosh} yoshda edi."],
            "66+": ["{ism} {yosh} yoshida urushdan keyingi tinch hayotni ko'rdi."],
        },
    },
    {
        "key": "stalin-1953",
        "weight": 1,
        "title": "Stalinning vafoti",
        "years": (1953, 1953),
        "text": "1953-yil 5-martda Iosif Stalin vafot etdi. Keyingi yillarda qatag'on qilinganlarning bir qismi "
                "oqlandi, lagerlardagi ko'plab mahbuslar ozod etilib uyiga qaytdi.",
        "variants": {
            "7-17": ["{ism} bu yili {yosh} yoshda edi."],
            "18-45": ["{ism} {yosh} yoshda edi."],
            "46-65": ["{ism} {yosh} yoshida bu o'zgarishlarni kuzatdi."],
            "66+": ["{ism} {yosh} yoshda edi."],
        },
    },
    {
        "key": "oq-oltin",
        "title": "«Oq oltin» yillari",
        "years": (1960, 1989),
        "text": "1960–1980-yillarda O'zbekiston butun ittifoq paxtasining qariyb uchdan ikki qismini yetishtirdi. Paxta «oq oltin» "
                "deb atalardi; maktab o'quvchilari, talabalar va xizmatchilar har kuzda paxta terimiga olib chiqilardi.",
        "variants": {
            "7-17": ["{ism} {yosh} yoshda edi — kuzning bir necha oyi maktab o'rniga paxta dalasida o'tgan avlod."],
            "18-45": ["{ism} bu yillarda {yosh} yoshda edi; kuz — terim degani edi."],
            "46-65": ["{ism} {yosh} yoshda edi."],
            "66+": ["{ism} {yosh} yoshida bu yillarni ko'rdi."],
        },
    },
    {
        "key": "toshkent-zilzila-1966",
        "weight": 1,
        "title": "Toshkent zilzilasi",
        "years": (1966, 1966),
        "text": "1966-yil 26-aprel tongida Toshkentda kuchli zilzila bo'ldi. Shaharning markaziy qismidagi ko'plab "
                "uylar vayron bo'ldi, minglab oilalar boshpanasiz qoldi. Shaharni butun ittifoq bo'ylab kelgan "
                "quruvchilar qayta qurdi.",
        "variants": {
            "7-17": ["{ism} {yosh} yoshda edi."],
            "18-45": ["{ism} {yosh} yoshda edi — bu xabarni butun respublika xavotir bilan kutgan."],
            "46-65": ["{ism} {yosh} yoshda edi."],
            "66+": ["{ism} {yosh} yoshda edi."],
        },
    },
    {
        "key": "orol",
        "weight": 1,
        "title": "Orol fojiasi",
        "years": (1970, 1990),
        "text": "1960-yillardan Amudaryo va Sirdaryo suvi dalalarga ko'proq olina boshlagach, Orol dengizi qurib bordi. "
                "1970–1980-yillarda fojia yaqqol ko'rinib qoldi: baliqchilik to'xtadi, havoga tuz va chang ko'tarildi.",
        "variants": {
            "7-17": ["{ism} {yosh} yoshda edi."],
            "18-45": ["{ism} {yosh} yoshda edi."],
            "46-65": ["{ism} {yosh} yoshda edi."],
            "66+": ["{ism} {yosh} yoshda edi."],
        },
    },
    {
        "key": "metro-1977",
        "weight": 1,
        "title": "Toshkent metrosi",
        "years": (1977, 1977),
        "text": "1977-yil 6-noyabrda Toshkent metrosi ochildi — Markaziy Osiyodagi birinchi metro.",
        "variants": {
            "7-17": ["{ism} {yosh} yoshda edi — metroning ilk yo'lovchilari orasida uning tengdoshlari ko'p edi."],
            "18-45": ["{ism} bu yili {yosh} yoshda edi."],
            "46-65": ["{ism} {yosh} yoshda edi."],
            "66+": ["{ism} {yosh} yoshda edi."],
        },
    },
    {
        "key": "afgon-1979",
        "title": "Afg'on urushi",
        "years": (1979, 1989),
        "text": "1979-yil dekabridan 1989-yil fevraligacha sovet qo'shinlari Afg'onistonda urush olib bordi. "
                "O'zbekistondan ham ko'plab yigitlar u yerda harbiy xizmatni o'tadi, ularning bir qismi qaytmadi.",
        "variants": {
            "7-17": ["{ism} bu yillarda {yosh} yoshda edi."],
            "18-45_m": ["{ism} {yosh} yoshda edi — harbiy xizmat yoshidagi yigitlar uchun bu tashvishli yillar edi."],
            "18-45_f": ["{ism} {yosh} yoshda edi."],
            "46-65": ["{ism} {yosh} yoshda edi va xizmatga ketgan o'g'illarni kutgan avlod vakili edi."],
            "66+": ["{ism} {yosh} yoshda edi."],
        },
    },
    {
        "key": "paxta-ishi",
        "weight": 1,
        "title": "«Paxta ishi»",
        "years": (1983, 1989),
        "text": "1983–1989-yillarda «paxta ishi» (yoki «o'zbek ishi») deb atalgan tergov o'tkazildi. Ko'plab rahbar va "
                "oddiy xodimlar qamoqqa olindi; mustaqillikdan keyin ularning bir qismi oqlandi.",
        "variants": {
            "18-45": ["{ism} bu yillarda {yosh} yoshda edi."],
            "46-65": ["{ism} {yosh} yoshda edi."],
            "66+": ["{ism} {yosh} yoshda edi."],
        },
    },
    {
        "key": "davlat-tili-1989",
        "weight": 1,
        "title": "O'zbek tiliga davlat tili maqomi",
        "years": (1989, 1989),
        "text": "1989-yil 21-oktabrda o'zbek tiliga davlat tili maqomi berildi.",
        "variants": {
            "7-17": ["{ism} {yosh} yoshda edi."],
            "18-45": ["{ism} {yosh} yoshda edi."],
            "46-65": ["{ism} {yosh} yoshda edi."],
            "66+": ["{ism} {yosh} yoshida ona tilining yangi maqomini ko'rdi."],
        },
    },
    {
        "key": "mustaqillik-1991",
        "weight": 3,
        "title": "Mustaqillik",
        "years": (1991, 1991),
        "text": "1991-yil 31-avgustda O'zbekiston mustaqilligi e'lon qilindi; 1-sentabr Mustaqillik kuni sifatida "
                "nishonlanadi. Bir yil ichida pul, chegara, maktab darsliklari va kundalik hayotning ko'p qismi o'zgardi.",
        "variants": {
            "unborn": ["{ism} mustaqillikdan keyin tug'ildi — u mustaqil O'zbekistonda ulg'aygan avlod vakili."],
            "0-6": ["{ism} {yosh} yoshda edi — u mustaqil O'zbekistonda ulg'aygan avlodning ilk vakillaridan."],
            "7-17": ["Mustaqillik e'lon qilinganida {ism} {yosh} yoshda edi: maktabdagi madhiya, bayroq va darsliklar ko'z oldida o'zgardi."],
            "18-45": ["{ism} mustaqillik yilida {yosh} yoshda edi — 1990-yillarning qiyin o'tish davrida oila yukini "
                      "ko'targan avlod vakili."],
            "46-65": ["{ism} {yosh} yoshida mustaqillikni ko'rdi — umrining katta qismini sovet davrida o'tkazgan holda."],
            "66+": ["{ism} {yosh} yoshida mustaqillikka yetib keldi: u bir umrda bir necha davrni ko'rgan."],
        },
    },
    {
        "key": "lotin-som-1993",
        "title": "Lotin alifbosi va so'm",
        "years": (1993, 1994),
        "text": "1993-yil sentabrida lotin yozuviga asoslangan yangi o'zbek alifbosi to'g'risida qonun qabul qilindi. "
                "1994-yil 1-iyuldan milliy valyuta — so'm muomalaga kiritildi.",
        "variants": {
            "7-17": ["{ism} {yosh} yoshda edi — maktabda yangi alifboni o'rgangan ilk avlodlardan."],
            "18-45": ["{ism} {yosh} yoshda edi."],
            "46-65": ["{ism} {yosh} yoshda edi."],
            "66+": ["{ism} {yosh} yoshda edi."],
        },
    },
    {
        "key": "migratsiya-2000",
        "title": "Mehnat migratsiyasi",
        "years": (2000, 2019),
        "text": "2000–2010-yillarda yuz minglab, turli hisoblarga ko'ra esa milliondan ortiq o'zbekistonliklar Rossiya, Qozog'iston va boshqa mamlakatlarga "
                "ishlashga ketdi. Ko'p oilalarda kimdir uzoqda ishlab, uydagilarga pul yuborardi.",
        "variants": {
            "7-17": ["{ism} {yosh} yoshda edi."],
            "18-45": ["{ism} bu yillarda {yosh} yoshda edi — aynan ishlashga ketganlarning yoshida."],
            "46-65": ["{ism} {yosh} yoshda edi."],
            "66+": ["{ism} {yosh} yoshda edi."],
        },
    },
    {
        "key": "samarqand-yunesko-2001",
        "weight": 1,
        "title": "Samarqand — YUNESKO ro'yxatida",
        "years": (2001, 2001),
        "region": "samarqand",
        "text": "2001-yilda Samarqand «Madaniyatlar chorrahasi» sifatida YUNESKOning Butunjahon merosi ro'yxatiga kiritildi.",
        "variants": {
            "7-17": ["{ism} {yosh} yoshda edi."],
            "18-45": ["{ism} {yosh} yoshda edi."],
            "46-65": ["{ism} {yosh} yoshda edi."],
            "66+": ["{ism} {yosh} yoshda edi."],
        },
    },
    {
        "key": "pandemiya-2020",
        "title": "Pandemiya",
        "years": (2020, 2021),
        "text": "2020-yil martida O'zbekistonda koronavirusning birinchi holati qayd etildi. Karantin bois to'ylar "
                "qoldirildi, maktablar masofaviy darsga o'tdi, qarindoshlar bir-birini ko'pincha faqat telefon orqali "
                "ko'rdi.",
        "variants": {
            "0-6": ["{ism} {yosh} yoshda edi."],
            "7-17": ["{ism} {yosh} yoshda edi — darslar televizor va telefon orqali o'tgan yillar."],
            "18-45": ["{ism} {yosh} yoshda edi."],
            "46-65": ["{ism} {yosh} yoshda edi."],
            "66+": ["{ism} {yosh} yoshda edi — eng ko'p ehtiyot bo'lish kerak bo'lgan yoshda."],
        },
    },
    {
        "key": "shht-2022",
        "weight": 1,
        "title": "Samarqandda ShHT sammiti",
        "years": (2022, 2022),
        "region": "samarqand",
        "text": "2022-yil sentabrida Samarqandda Shanxay hamkorlik tashkilotining sammiti bo'lib o'tdi.",
        "variants": {
            "any": ["{ism} bu yili {yosh} yoshda edi."],
        },
    },
]


# Region blocks: the «Ona yurt» section. `opening` has a line for each level
# of place the family's data reaches; {joy} is the place name itself.
HUDUDLAR = [
    {
        "key": "hudud-samarqand",
        "title": "Samarqand",
        "region": "samarqand",
        "opening": {
            "village": ["Oilaning ildizi {joy} bilan bog'liq — Samarqand vohasidagi qishloqlardan biri bilan."],
            "district": ["Oilaning ildizi {joy} bilan bog'liq — Samarqand vohasining bir bo'lagi bilan."],
            "region": ["Oilaning ildizi Samarqand vohasida."],
            "guess": ["Oila, ehtimol, {joy} atrofida yashagan — Samarqand vohasida."],
        },
        "text": [
            "Samarqand — dunyoning eng qadimgi shaharlaridan biri: 2007-yilda uning 2750 yilligi nishonlangan. "
            "Buyuk ipak yo'lining chorrahasida joylashgan bu shahar 1370-yildan Amir Temur davlatining poytaxti bo'lgan.",
            "Registon maydoni, Bibixonim masjidi, Shohi Zinda, Go'ri Amir maqbarasi va Mirzo Ulug'bek rasadxonasi "
            "voha xalqining ko'p asrlik tarixidan dalolat beradi.",
            "Voha azaldan bog'dorchilik, dehqonchilik va hunarmandchilik bilan mashhur. O'rta asrlarda Samarqand "
            "qog'ozi uzoq-uzoqlarda ham tanilgan.",
            "XX asrda Samarqand O'zbekiston SSRning birinchi poytaxti bo'ldi (1925–1930). 2001-yilda shahar "
            "YUNESKOning Butunjahon merosi ro'yxatiga kiritildi.",
        ],
    },
    {
        "key": "hudud-fargona-vodiysi",
        "title": "Farg'ona vodiysi",
        "region": "fargona_vodiysi",
        "opening": {
            "village": ["Oilaning ildizi {joy} bilan bog'liq — tog'lar bag'ridagi Farg'ona vodiysining bir qishlog'i bilan."],
            "district": ["Oilaning ildizi {joy} bilan bog'liq — Farg'ona vodiysining bir go'shasi bilan."],
            "region": ["Oilaning ildizi Farg'ona vodiysida."],
            "guess": ["Oila, ehtimol, {joy} atrofida yashagan — Farg'ona vodiysida."],
        },
        "text": [
            "Farg'ona vodiysi — uch tomondan tog'lar bilan o'ralgan, Sirdaryo va uning irmoqlari sug'oradigan unumdor "
            "o'lka. Bu yerda qadimdan zich aholi yashab, dehqonchilik va hunarmandchilik rivojlangan.",
            "Andijon — Zahiriddin Muhammad Boburning tug'ilgan shahri (1483). XVIII asr boshidan 1876-yilgacha vodiyda "
            "Qo'qon xonligi hukm surgan.",
            "Marg'ilon atlas va adrasi (2017-yildan YUNESKO nomoddiy merosi ro'yxatida) va Rishton kulolchiligi vodiy "
            "hunarmandlarining nomini uzoqlarga yetkazgan.",
            "XX asrda vodiy katta voqealarga guvoh bo'ldi: 1898-yilgi Andijon qo'zg'oloni, 1917-yilda Qo'qonda e'lon "
            "qilingan Turkiston muxtoriyati, 1939-yilda xalq qo'li bilan qazilgan Katta Farg'ona kanali.",
        ],
    },
    {
        "key": "hudud-toshkent",
        "title": "Toshkent",
        "region": "toshkent",
        "opening": {
            "village": ["Oilaning ildizi {joy} bilan bog'liq — Toshkent vohasidagi joylardan biri bilan."],
            "district": ["Oilaning ildizi {joy} bilan bog'liq — Toshkent vohasining bir bo'lagi bilan."],
            "region": ["Oilaning ildizi Toshkent vohasida."],
            "guess": ["Oila, ehtimol, {joy} atrofida yashagan — Toshkent vohasida."],
        },
        "text": [
            "Toshkent vohasi qadimda Choch (Shosh) deb atalgan. Chirchiq va Ohangaron vodiylaridagi bu o'lka asrlar "
            "davomida savdo va hunarmandchilik markazi bo'lib kelgan.",
            "Ko'kaldosh madrasasi, Hazrati Imom majmuasi va Chorsu bozori shaharning ko'p asrlik tarixini eslatadi.",
            "1865-yilda shahar Rossiya imperiyasi tomonidan bosib olindi, 1867-yildan esa Turkiston "
            "general-gubernatorligining markazi bo'ldi. 1930-yildan Toshkent O'zbekiston poytaxti.",
            "1966-yilgi zilziladan keyin shahar deyarli qayta qurildi; 1977-yilda Markaziy Osiyodagi birinchi metro "
            "aynan Toshkentda ochildi.",
        ],
    },
    {
        "key": "hudud-buxoro",
        "title": "Buxoro",
        "region": "buxoro",
        "opening": {
            "village": ["Oilaning ildizi {joy} bilan bog'liq — Buxoro vohasidagi qishloqlardan biri bilan."],
            "district": ["Oilaning ildizi {joy} bilan bog'liq — Buxoro vohasining bir bo'lagi bilan."],
            "region": ["Oilaning ildizi Buxoro vohasida."],
            "guess": ["Oila, ehtimol, {joy} atrofida yashagan — Buxoro vohasida."],
        },
        "text": [
            "Buxoro — Zarafshon etagidagi qadimiy shahar: 1997-yilda uning 2500 yilligi nishonlangan. IX–X asrlarda "
            "u Somoniylar davlatining poytaxti bo'lgan.",
            "Ismoil Somoniy maqbarasi, Minorai Kalon, Ark qal'asi va ko'plab madrasalar shaharni ochiq osmon ostidagi "
            "muzeyga aylantirgan. Buxoro yaqinidagi Afshona qishlog'ida Abu Ali ibn Sino tug'ilgan.",
                        "1920-yilgacha bu yerda Buxoro amirligi hukm surgan. 1993-yilda shaharning tarixiy markazi YUNESKOning "
            "Butunjahon merosi ro'yxatiga kiritilgan.",
        ],
    },
    {
        "key": "hudud-xorazm",
        "title": "Xorazm",
        "region": "xorazm",
        "opening": {
            "village": ["Oilaning ildizi {joy} bilan bog'liq — Amudaryo bo'yidagi Xorazm vohasining bir qishlog'i bilan."],
            "district": ["Oilaning ildizi {joy} bilan bog'liq — Xorazm vohasining bir bo'lagi bilan."],
            "region": ["Oilaning ildizi Amudaryoning quyi oqimida, Xorazm vohasida."],
            "guess": ["Oila, ehtimol, {joy} atrofida yashagan — Xorazm vohasida."],
        },
        "text": [
            "Xorazm — Amudaryoning quyi oqimidagi qadimiy voha. Muhammad al-Xorazmiy va Abu Rayhon Beruniy shu "
            "zamindan chiqqan.",
            "Xivadagi Ichan qal'a — butun bir shahar-muzey; u 1990-yilda YUNESKOning Butunjahon merosi ro'yxatiga kirgan.",
            "Voha «Lazgi» raqsi bilan mashhur: u 2019-yilda YUNESKOning nomoddiy madaniy merosi ro'yxatiga kiritilgan.",
            "1920-yilgacha bu yerda Xiva xonligi hukm surgan.",
        ],
    },
    {
        "key": "hudud-umumiy",
        "title": "Turkiston va O'zbekiston",
        "region": "uz",
        "opening": {
            "village": ["Oilaning ildizi {joy} bilan bog'liq."],
            "district": ["Oilaning ildizi {joy} bilan bog'liq."],
            "region": ["Oilaning ildizi {joy} bilan bog'liq."],
            "guess": ["Oila, ehtimol, {joy} atrofida yashagan."],
            "generic": ["Oilaning ildizi — Amudaryo va Sirdaryo oralig'idagi qadimiy o'lkada."],
        },
        "text": [
            "Amudaryo va Sirdaryo oralig'idagi bu o'lka ming yillar davomida dehqonchilik, savdo va hunarmandchilik "
            "markazi bo'lgan; Buyuk ipak yo'li uning shaharlaridan o'tgan.",
            "XIX asrda o'lka Buxoro amirligi, Xiva va Qo'qon xonliklariga bo'lingan edi; keyin «Turkiston» nomi bilan "
            "Rossiya imperiyasi tarkibiga kirdi. 1924-yilda O'zbekiston SSR tuzildi, 1991-yilda esa mustaqil "
            "O'zbekiston e'lon qilindi.",
        ],
    },
]


# Who checked the blocks above, and against what. At least two sources a
# block; the admin panel shows them, and the chapter's closing note says
# the history parts were checked against open sources.
VERIFIED_BY = "Claude (internet manbalari)"
VERIFIED_ON = "2026-12-18"

MANBALAR = {
    "rossiya-bosqini": [
        "https://en.wikipedia.org/wiki/Russian_Turkestan",
        "https://academics.hamilton.edu/central-asian-history/keller-russian-turkestan",
        "https://en.wikipedia.org/wiki/Khanate_of_Kokand",
    ],
    "temir-yol-1888": [
        "https://en.wikipedia.org/wiki/Trans-Caspian_railway",
        "https://railway.uz/en/gazhk/istoriya_zheleznykh_dorog/",
        "https://history.state.gov/historicaldocuments/frus1888p2/d241",
    ],
    "andijon-1898": [
        "https://en.wikipedia.org/wiki/Andijan_uprising_of_1898",
        "https://muse.jhu.edu/article/507830/summary",
    ],
    "jadidlar": [
        "https://en.wikipedia.org/wiki/Mahmud_Khoja_Behbudiy",
        "https://resolve.cambridge.org/core/journals/slavic-review/article/beginnings-of-the-modern-turkestanian-theater/7388AD4A14FF7C1C255C5024FD052C1F",
        "https://uza.uz/ar/posts/ibratxonaga-aylangan-tomoshagoh-behbudiy-turkiston-uchun-nega-aynan-teatrni-tanladi_875559",
    ],
    "birinchi-jahon": [
        "https://encyclopedia.1914-1918-online.net/article/turkestan/",
        "https://ora.ox.ac.uk/objects/uuid:b3b572cb-a1cb-4f88-ab9f-725afc303fe0/files/s5d86p1920",
    ],
    "mardikorlik-1916": [
        "https://en.wikipedia.org/wiki/Central_Asian_revolt_of_1916",
        "https://en.wikipedia.org/wiki/Jizzakh_uprising",
        "https://www.rferl.org/a/qishloq-ovozi-remembering-great-urkun/27706415.html",
    ],
    "inqilob-1917": [
        "https://en.wikipedia.org/wiki/Turkestan_Autonomy",
        "https://bigenc.ru/c/kokandskaia-avtonomiia-86ac19",
        "https://media.neliti.com/media/publications/599360-history-of-the-famine-in-the-fergana-val-0f042aa7.pdf",
    ],
    "notinch-yillar": [
        "https://en.wikipedia.org/wiki/Basmachi_movement",
        "https://apps.dtic.mil/sti/pdfs/ADA485594.pdf",
    ],
    "buxoro-xiva-1920": [
        "https://en.wikipedia.org/wiki/Khorezm_People%27s_Soviet_Republic",
        "https://en.wikipedia.org/wiki/Bukharan_People%27s_Soviet_Republic",
        "https://en.wikipedia.org/wiki/Khanate_of_Khiva",
    ],
    "ozssr-1924": [
        "https://en.wikipedia.org/wiki/Uzbek_Soviet_Socialist_Republic",
        "https://kun.uz/en/news/2025/11/22/border-politics-and-economic-logic-why-did-uzbekistan-move-its-capital-from-samarkand-to-tashkent-95-years-ago",
    ],
    "hujum-1927": [
        "https://en.wikipedia.org/wiki/Hujum",
        "https://russiasperiphery.pages.wm.edu/central-asia/general/hujum/",
    ],
    "yozuv-almashinuvi": [
        "https://en.wikipedia.org/wiki/Uzbek_alphabet",
        "https://thediplomat.com/2023/01/uzbekistans-drawn-out-journey-from-cyrillic-to-latin-script",
    ],
    "kolxozlashtirish": [
        "https://en.wikipedia.org/wiki/Dekulakization",
        "https://inlibrary.uz/index.php/mmms/article/view/109378",
        "https://journals.nuu.uz/index.php/1/article/view/326/36",
    ],
    "qatagon-1937": [
        "https://en.wikipedia.org/wiki/Abdulla_Qodiriy",
        "https://kun.uz/en/news/2022/10/04/horrors-of-october-4-historian-speaks-about-chulpans-execution-repression-of-jadids",
        "https://daryo.uz/2020/10/04/ozbekning-tarixidagi-eng-qora-kunlardan-biri/",
    ],
    "fargona-kanali-1939": [
        "https://en.wikipedia.org/wiki/Great_Fergana_Canal",
        "https://soviethistory.msu.edu/1939/great-fergana-canal/",
        "https://daviscenter.fas.harvard.edu/insights/moving-waters-soviet-uzbekistan",
    ],
    "ikkinchi-jahon": [
        "https://www.un.int/uzbekistan/news/uzbekistan-those-who-lost-their-lives-second-world-war-and-home-front-workers-are-remembered",
        "https://kun.uz/en/news/2025/05/02/wwii-veterans-in-uzbekistan-to-receive-financial-rewards-president-mirziyoyev-signs-decree",
        "https://www.rferl.org/a/soviet-era-monument-return-tashkent-central-square/29189961.html",
        "https://www.peripheralhistories.co.uk/post/adoption-integration-of-displaced-soviet-children-during-the-great-patriotic-war-in-the-uzbek-ssr",
    ],
    "tiklanish-1950": [
        "https://en.wikipedia.org/wiki/Mirzacho%CA%BBl",
        "https://www.atlantis-press.com/article/126024056.pdf",
    ],
    "stalin-1953": [
        "https://soviethistory.msu.edu/1954/prisoners-return/",
        "https://en.wikipedia.org/wiki/Rehabilitation_(Soviet)",
    ],
    "oq-oltin": [
        "https://en.wikipedia.org/wiki/Cotton_production_in_Uzbekistan",
        "https://daryo.uz/en/2024/11/13/the-curse-of-white-gold-how-cotton-enslaved-uzbekistan-1202824/",
    ],
    "toshkent-zilzila-1966": [
        "https://en.wikipedia.org/wiki/1966_Tashkent_earthquake",
        "https://michaelharrison.org.uk/tag/tashkent/",
    ],
    "orol": [
        "https://www.unccd.int/index.php/mn/node/26203",
        "https://apps.npr.org/aral-sea-shrinking-map",
    ],
    "metro-1977": [
        "https://en.wikipedia.org/wiki/Tashkent_Metro",
        "https://www.advantour.com/uzbekistan/tashkent/metro.htm",
    ],
    "afgon-1979": [
        "https://kun.uz/news/2022/06/21/sovetlarning-maxfiy-quroli-afgonistonga-yuborilgan-musulmon-batalonlari-haqida",
        "https://podrobno.uz/lp/voynabolitvmoeydusheschemstolknulisuzbekistantsyvoevavshievafganistane/",
    ],
    "paxta-ishi": [
        "https://en.wikipedia.org/wiki/Uzbek_cotton_scandal",
        "https://www.rferl.org/a/uzbekistan-usmonhojaev--societ-leader-exonerated/28165725.html",
    ],
    "davlat-tili-1989": [
        "https://www.cambridge.org/core/journals/nationalities-papers/article/abs/problems-of-language-law-implementation-in-uzbekistan/AD63F987E344DA01ADFCB97804C5B64D",
        "https://www.refworld.org/legal/legislation/natlegbod/1989/en/16836",
    ],
    "mustaqillik-1991": [
        "https://president.uz/en/lists/view/2954",
        "https://archontology.org/nations/uzbekistan/01_polity1.php",
    ],
    "lotin-som-1993": [
        "https://lex.uz/docs/6808607",
        "https://cbu.uz/en/press_center/question_answer/3809/",
        "https://kun.uz/en/news/2024/07/01/uzbekistans-national-currency-turns-30",
    ],
    "migratsiya-2000": [
        "https://carnegieendowment.org/research/2012/06/central-asias-migrant-headache?lang=en",
        "https://thediplomat.com/2024/04/how-are-patterns-of-labor-migration-from-uzbekistan-changing",
    ],
    "samarqand-yunesko-2001": [
        "https://whc.unesco.org/en/statesparties/uz",
        "https://en.wikipedia.org/wiki/List_of_World_Heritage_Sites_in_Uzbekistan",
    ],
    "pandemiya-2020": [
        "https://en.wikipedia.org/wiki/COVID-19_pandemic_in_Uzbekistan",
        "https://m.kun.uz/en/news/2020/03/15/first-coronavirus-case-confirmed-in-uzbekistan",
    ],
    "shht-2022": [
        "https://en.wikipedia.org/wiki/2022_SCO_summit",
        "https://kun.uz/en/news/2022/09/17/sco-member-states-sign-44-documents-in-samarkand-summit",
    ],
    "hudud-samarqand": [
        "https://www.uzdaily.uz/en/post/1112",
        "https://depts.washington.edu/silkroad/exhibit/timurids/essay.html",
        "https://whc.unesco.org/en/statesparties/uz",
    ],
    "hudud-fargona-vodiysi": [
        "https://en.wikipedia.org/wiki/Babur",
        "https://en.wikipedia.org/wiki/Khanate_of_Kokand",
        "https://ich.unesco.org/en/decisions/12.COM/11.E.4",
    ],
    "hudud-toshkent": [
        "https://en.wikipedia.org/wiki/Tashkent",
        "https://en.wikipedia.org/wiki/Russian_Turkestan",
        "https://en.wikipedia.org/wiki/Tashkent_Metro",
    ],
    "hudud-buxoro": [
        "https://khivamuseum.uz/en/node/183",
        "https://en.wikipedia.org/wiki/Samanid_mausoleum",
        "https://en.wikipedia.org/wiki/Avicenna",
        "https://whc.unesco.org/en/list/602",
    ],
    "hudud-xorazm": [
        "https://mathshistory.st-andrews.ac.uk/Biographies/Al-Biruni/",
        "https://en.wikipedia.org/wiki/Al-Khwarizmi",
        "https://ich.unesco.org/en/Decisions/14.COM/10.b.41",
        "https://en.wikipedia.org/wiki/List_of_World_Heritage_Sites_in_Uzbekistan",
    ],
    "hudud-umumiy": [
        "https://en.wikipedia.org/wiki/Russian_Turkestan",
        "https://en.wikipedia.org/wiki/Uzbek_Soviet_Socialist_Republic",
        "https://president.uz/en/lists/view/2954",
    ],
}
