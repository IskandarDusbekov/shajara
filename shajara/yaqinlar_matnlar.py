"""Ready texts for «Yaqinlarni eslash»: what the user may send to a relative.

Every text is for the user to copy and send themselves; the bot never writes
to relatives. Texts ask nothing back (no «yaxshimisiz?»), so the relative
only has to be glad, not to answer.

{murojaat} — how the user addresses them (Onajon, Amaki, Ukajon…),
{ism} — the relative's first name (for siblings of unknown age and cousins).
"""

# relation group → texts
MEHR = {
    "ota-ona": [
        "{murojaat}, shunchaki eslab qoldim. Siz borligingiz uchun har kuni shukr qilaman. 🤲",
        "{murojaat}, duolaringiz doim men bilan. Sizni juda yaxshi ko'raman.",
        "{murojaat}, bugun sizni o'ylab ketdim. Menga bergan hamma narsangiz uchun rahmat.",
        "{murojaat}, Alloh sizni panohida asrasin, umringizni uzoq qilsin. Siz men uchun eng qadrli insonsiz.",
        "{murojaat}, qayerda bo'lsam ham, yuragim siz bilan. Sog'-salomat bo'ling.",
        "{murojaat}, bolaligimdagi g'amxo'rligingizni hech unutmayman. Rahmat sizga.",
        "{murojaat}, sizni sog'indim. Yaqinda albatta oldingizga boraman.",
    ],
    "bobo-buvi": [
        "{murojaat}, sizni sog'indim. Siz oilamizning ildizisiz. 🌳",
        "{murojaat}, duolaringiz bizga doim panoh. Alloh sizga sog'lik bersin.",
        "{murojaat}, bolaligimda aytib bergan hikoyalaringiz hali ham esimda. Rahmat sizga.",
        "{murojaat}, siz borsiz, shuning uchun uyimiz to'kin. Umringiz uzoq bo'lsin.",
        "{murojaat}, bugun sizni eslab, ko'nglim yorishdi. Sizni juda yaxshi ko'raman.",
        "{murojaat}, nasihatlaringiz hayotimda doim yo'l ko'rsatadi. Rahmat sizga.",
    ],
    "katta": [
        "Assalomu alaykum, {murojaat}! Shunchaki eslab qoldim. Siz biz uchun qadrli insonsiz.",
        "{murojaat}, bugun sizni eslab ketdim. Alloh sizni va oilangizni panohida asrasin.",
        "{murojaat}, bolaligimda ko'rsatgan mehringizni hech unutmayman. Rahmat sizga.",
        "{murojaat}, siz kabi yaqinlarim borligidan faxrlanaman. Sog'-salomat bo'ling.",
        "{murojaat}, ancha bo'ldi ko'rishmaganimizga. Sizni va oilangizni sog'indim.",
        "{murojaat}, duolaringizni so'rab qolaman. Xonadoningizga baraka tilayman.",
        "{murojaat}, sizni eslasam, ko'nglim iliq bo'ladi. Doim omon bo'ling.",
    ],
    "aka-opa": [
        "{murojaat}, shunchaki eslab qoldim. Siz borligingiz uchun men baxtliman.",
        "{murojaat}, bolaligimizdagi g'amxo'rligingizni hech unutmayman. Rahmat sizga.",
        "{murojaat}, siz menga doim tayanch bo'lgansiz. Sizni juda qadrlayman.",
        "{murojaat}, ancha bo'ldi gaplashmaganimizga. Sizni sog'indim.",
        "{murojaat}, Alloh sizga va oilangizga sog'lik, baraka bersin.",
        "{murojaat}, siz bilan faxrlanaman. Doim yoningizdaman.",
    ],
    "uka-singil": [
        "{murojaat}, shunchaki eslab qoldim. Sen bilan faxrlanaman. 😊",
        "{murojaat}, nima bo'lsa ham, men doim yoningdaman. Buni bilib qo'y.",
        "{murojaat}, yo'qolib ketding-ku! Seni sog'indim, ishlaring yaxshi bo'lsin. 😄",
        "{murojaat}, bolaligimizdagi o'yinlarimiz esimga tushdi. Juda yaxshi kunlar edi.",
        "{murojaat}, Alloh senga omad va baraka bersin. Doim kulib yur.",
        "{murojaat}, sen borligingdan xursandman. Bir ko'rishaylik.",
    ],
    "jigar": [
        "{ism}, shunchaki eslab qoldim. Siz men uchun qadrli insonsiz.",
        "{ism}, bolaligimiz esimga tushdi. Siz borligingizdan xursandman.",
        "{ism}, ancha bo'ldi gaplashmaganimizga. Sizni sog'indim.",
        "{ism}, Alloh sizga va oilangizga baraka bersin.",
        "{ism}, nima bo'lsa ham, men doim yoningizdaman.",
        "{ism}, siz bilan faxrlanaman. Bir ko'rishaylik.",
    ],
    "vachcha": [
        "Salom, {ism}! Bir eslab qoldim, bolalikdagi kunlarimiz esimga tushdi. 😊",
        "{ism}, ancha bo'ldi ko'rishmaganimizga. Bir yig'ilishaylik!",
        "{ism}, oilamizning bir bo'lagi ekansiz, shunga xursandman. Doim omon bo'ling.",
        "{ism}, faqat to'ylarda emas, oddiy kunda ham ko'rishaylik. Sizni eslab qoldim.",
        "{ism}, bolalikda birga o'ynaganlarimiz hali ham esimda. Yaxshi kunlar edi! 😄",
        "{ism}, Alloh sizga va oilangizga baraka bersin. Qarindoshlik rishtamiz mustahkam bo'lsin.",
    ],
}

TABRIK = {
    "ota-ona": [
        "{murojaat}, tug'ilgan kuningiz muborak! 🎂 Alloh sizga uzoq umr, sog'lik bersin. Siz borligingiz uchun shukr qilaman.",
        "{murojaat}, tavallud kuningiz bilan! Duolaringiz doim boshimizda bo'lsin. Sizni juda yaxshi ko'raman. 💐",
        "{murojaat}, bugun siz uchun eng aziz kun. Umringiz uzoq, xonadoningiz to'kin bo'lsin! 🎂",
    ],
    "bobo-buvi": [
        "{murojaat}, tug'ilgan kuningiz muborak! 🎂 Siz oilamizning ildizisiz. Alloh sizga sog'lik va uzoq umr bersin.",
        "{murojaat}, tavallud kuningiz bilan! Duolaringiz bizga doim panoh bo'lsin. 💐",
        "{murojaat}, bugun sizning kuningiz! Nevaralaringiz sizni juda yaxshi ko'radi. 🎂",
    ],
    "katta": [
        "{murojaat}, tug'ilgan kuningiz muborak! 🎂 Sizga sog'lik, xonadoningizga baraka tilayman.",
        "{murojaat}, tavallud kuningiz bilan! Alloh umringizni uzoq, kunlaringizni charog'on qilsin. 💐",
        "Assalomu alaykum, {murojaat}! Tug'ilgan kuningiz bilan chin dildan tabriklayman. Doim omon bo'ling! 🎂",
    ],
    "aka-opa": [
        "{murojaat}, tug'ilgan kuningiz muborak! 🎂 Siz menga doim tayanch bo'lgansiz. Baxtli bo'ling!",
        "{murojaat}, tavallud kuningiz bilan! Orzularingiz ushalsin, oilangiz doim sog' bo'lsin. 💐",
        "{murojaat}, bugun sizning kuningiz! Siz bilan faxrlanaman, umringiz uzoq bo'lsin. 🎂",
    ],
    "uka-singil": [
        "{murojaat}, tug'ilgan kuning muborak! 🎂 Hamma orzularing ushalsin. Sen bilan faxrlanaman!",
        "{murojaat}, tavallud kuning bilan! Doim kulib yur, omad doim yoningda bo'lsin. 🎉",
        "{murojaat}, bugun sening kuning! Seni juda yaxshi ko'raman. Baxtli bo'l! 🎂",
    ],
    "jigar": [
        "{ism}, tug'ilgan kuningiz muborak! 🎂 Orzularingiz ushalsin, doim baxtli bo'ling.",
        "{ism}, tavallud kuningiz bilan! Alloh sizga sog'lik va baraka bersin. 💐",
        "{ism}, bugun sizning kuningiz! Siz bilan faxrlanaman. 🎂",
    ],
    "vachcha": [
        "{ism}, tug'ilgan kuningiz muborak! 🎉 Omad va baxt doim yoningizda bo'lsin.",
        "{ism}, tavallud kuningiz bilan! Bir yig'ilib nishonlaymiz! 🎂",
        "{ism}, bugun sizning kuningiz! Chin dildan tabriklayman. 💐",
    ],
}

# What the bot says to the user above the ready text. {who} is «Rustam
# amakingiz», «otangiz»…; {Who} the same with a capital first letter.
SARLAVHA = [
    "🌿 Bugun <b>{who}</b>ni bir eslab qo'ying.",
    "🌿 <b>{Who}</b>ga bir iliq so'z yuboring, ko'ngli ko'tariladi.",
    "🌿 Yaqinlarni eslash savobli ish. Bugun <b>{who}</b>ni eslaylik.",
]
