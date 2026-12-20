"""Frequent words in SK/CZ/DE/EN (3+ letters). Used only to tell real OCR text from the noise a sideways or upside-down page produces."""
_WORDS = """
ako alebo ani bol bola bolo boli byť bude budú čím dňa dni ešte jeho jej ich iba jeden jedna jedno každý kde keď ktorý ktorá ktoré ktorí ktorého ktorej
lebo len medzi môže môžu nemá nie než niektoré pod podľa potom pred preto pretože pri pričom sme som ste sú svoj svoje tak tam teda tento táto toto tiež
tých tým uvedený uvedená uvedené však vždy zmluva zmluvy zmluvou zmluvných strana strany stranou článok článku bod bodu odsek súd súdu súdom okresný
krajský žalobca žalobcu žalovaný žalovaného návrh návrhu konanie konania rozsudok rozhodnutie zákona zákon zákonom podľa platnosti dátum dátumu podpis
meno priezvisko narodený narodená narodenia bytom trvale pobytom adresa adrese číslo čísla telefón účet sumu suma výške eur dlžník veriteľ predávajúci
kupujúci prenajímateľ nájomca splnomocnenie plnomocenstvo splnomocňujem kancelária advokátsku advokát advokátka veci vec vymáhania pohľadávky nároku
jako nebo jsou jsem jsme jste který která které kteří kterou jejich není nebo také podle mezi proto protože při smlouva smlouvy smlouvou soud soudu
okresní krajský žalobce žalovaný návrh řízení rozsudek rozhodnutí zákona jméno příjmení narozen narozena bytem trvale pobytem adresa číslo datum
podpis plná moc kupující prodávající pronajímatel nájemce věc věci částku částka korun dne roku této tohoto tento tato toto
the and for with from that this which are was were been have has had not but all any can will would shall should may must its his her their our
your they them there here date name address born court agreement party parties section clause between hereby witness statement signed signature
under above below such other each without within upon claimant defendant respondent applicant
und der die das den dem des ein eine einer eines einem mit von für auf nicht sich wir sie ihr ihre ihren ihnen sehr geehrte geehrter herrn frau
datum name adresse geboren geborene gericht vertrag vertrages ist sind war waren wird werden wurde hat haben bei als oder auch nach über unter zur zum
durch gegen ohne bitte vielen dank mit freundlichen grüßen sowie dass diese dieser dieses wegen aufgrund kläger beklagte beklagten antrag urteil
"""
WORDS = frozenset(w for w in _WORDS.split() if len(w) >= 3)
