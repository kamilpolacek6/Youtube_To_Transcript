# ytt jako rozšíření prohlížeče

První vývojová verze pro Chrome/Chromium, Edge, Brave a Firefox. Kliknutí na ikonu
otevře kartu s odkazem z aktuálního videa. Druhý klik na **Přepsat a shrnout**
získá přepis, automaticky jej uloží, předá ho tvému Codexu a zobrazí české
shrnutí i zpětnou vazbu. Výsledek najdeš přímo v rozšíření.

Rozšíření používá **stávající lokální Python + yt-dlp**. Volitelně použije stejný
Whisper jako CLI. Je proto potřeba jednorázově nainstalovat také lokální propojení.
Nejde o samostatný přepisovač bez Pythonu ani o publikovaný doplněk v obchodě.

## 1. Připrav nástroj a balíčky

V adresáři projektu:

```bash
./install.sh
python3 browser/build.py
```

Pokud již CLI funguje, první příkaz můžeš přeskočit. Sestavení nepotřebuje npm
ani další Python balíčky. Výsledek je v `browser/dist/`.

## 2. Načti rozšíření

### Chrome, Chromium, Edge, Brave

**Složka `browser/dist/chrome` je společná pro všechny čtyři prohlížeče.**
Rozdíl je v registračním příkazu: pro Chromium použij `chromium`, pro Chrome
`chrome`. Zpětné lomítko před podtržítkem v `Youtube_To_Transcript` do cesty nepatří.

**Chromium instalované přes Snap tato verze propojení nepodporuje.** Správné ID
samo o sobě nestačí. Použij běžný Google Chrome nebo Chromium mimo Snap.
Instalátor rozpozná situaci, kdy je dané ID načtené pouze v profilu Chromium
Snap, a místo falešného potvrzení instalace vypíše vysvětlení.

1. Otevři `chrome://extensions` (v Edge `edge://extensions`, v Brave `brave://extensions`).
2. Zapni **Režim pro vývojáře** a zvol **Načíst rozbalené**.
3. Vyber složku `browser/dist/chrome`.
4. Zkopíruj ID rozšíření z jeho karty (32 písmen) a zaregistruj propojení:

```bash
python3 browser/install_host.py chrome ID_ROZSIRENI
```

Pro jiný prohlížeč použij místo `chrome` hodnotu `chromium`, `edge` nebo `brave`.
Každý prohlížeč musí mít vlastní registraci se svým skutečným ID. Konkrétní
příkaz s ID ukazuje také rozšíření pod „První spuštění a instalace“.

### Firefox

1. Otevři `about:debugging#/runtime/this-firefox`.
2. Klikni na **Načíst dočasný doplněk** a vyber `browser/dist/firefox/manifest.json`.
3. V adresáři projektu spusť:

```bash
python3 browser/install_host.py firefox
```

Dočasný doplněk je po restartu Firefoxu potřeba načíst znovu. Trvalá distribuce
do běžného Firefoxu vyžaduje podepsání přes Mozilla Add-ons; ZIP z tohoto projektu
není podepsaný instalační balíček. Viz [dočasná instalace ve Firefoxu](https://extensionworkshop.com/documentation/develop/temporary-installation-in-firefox/).

## 3. Přepis a AI na dva kliky

Pro automatické shrnutí potřebuješ **Codex CLI přihlášený k účtu ChatGPT**.
Ověříš ho příkazem `codex login status`; pokud je třeba, jednou spusť `codex login`.
Rozšíření najde CLI v PATH i v podporovaných umístěních aplikace Codex.
Nepotřebuje vlastní API klíč. Shrnutí používá limity přihlášeného účtu.
Model je výslovně nastavený na **GPT-6 Astra (`gpt-6-astra`) s reasoning effortem
`high` (vysoký)**. Stejné nastavení platí pro shrnutí, zpětnou vazbu, dílčí části
i závěrečné spojení. Je vidět v rozšíření a v uloženém souboru shrnutí.
Používá se bez ohledu na model a effort v desktopové konverzaci či uživatelském
configu; při nedostupnosti modelu se zobrazí chyba, jiný model se automaticky nevybere.
Viz [Codex v neinteraktivním režimu](https://learn.chatgpt.com/docs/non-interactive-mode).

1. U otevřeného YouTube videa klikni na **ikonu ytt**. Adresa se vyplní sama.
2. Klikni na **Přepsat a shrnout** a nech kartu otevřenou, dokud se nezobrazí výsledek.

Pod odkazem je volitelné pole **Popis** pro požadavky ke konkrétnímu videu,
například „Shrň do pěti bodů, zaměř se na rizika a praktické kroky.“ Můžeš určit
zaměření, délku, jazyk, formát nebo otázky. Prázdné pole zachová běžné shrnutí
a zpětnou vazbu. Požadavek se předá i při dělení dlouhého videa na části.
Limit je 4 000 znaků. Pole se neukládá jako společné nastavení; po otevření nové
karty nebo obnovení stránky je prázdné. Akce **Pouze získat přepis** ho nepoužívá.

Automaticky vznikne nová soukromá podsložka `transcripts/ID_nahodnySuffix/`
v tomto projektu, se soubory `ID_prepis.txt` a `ID_shrnuti.md`. Každý běh má
vlastní složku, takže předchozí výsledek nepřepíše. Cestu uvidíš pod odpovědí.
Není potřeba dialog pro uložení, kopírování ani přikládání souboru do chatu.

Vpravo můžeš přepínat mezi **Shrnutí a zpětná vazba** a **Celý přepis**.
Kopírování a **Stáhnout kopii** pracují právě se zobrazeným výsledkem.
AI odpovídá v rozšíření, nevkládá odpověď do už otevřené konverzace v Codexu.
Shrnuje hlavní myšlenky, hodnotí argumentaci a označuje tvrzení k ověření.
Neprovádí nezávislé vyhledávání a ověřování faktů.
Webové vyhledávání, shell, ovládání prohlížeče, aplikace a pluginy jsou pro toto
spuštění vypnuté. Rozšíření také nepřebírá historii desktopové konverzace a nemá
navazující chat. Model tedy dostává užší kontext i možnosti než v této desktopové
aplikaci; samotná změna modelu nebo effortu tyto schopnosti nezapíná.

**Přepis se při této akci odešle do OpenAI přes Codex.** Cookies YouTube se
používají jen pro získání titulků a do AI se neposílají. Akce **Pouze získat přepis**
AI nevolá; umožňuje zvolit TXT, zadání pro AI, plynulý text, SRT nebo JSON
v části Další možnosti. Automatická analýza vždy používá text s časovými značkami.

Pokud AI selže nebo ji zrušíš, již hotový přepis zůstane v počítači i na kartě.
Zavření karty ukončí běžící úlohu; uložené soubory zůstanou. Znovuspuštění
zahájí nový přepis a analýzu. Během práce lze přepínat na jiné karty.

Delší přepisy se beze ztráty znaků rozdělí do částí po nejvýše 60 000 znacích.
Codex zpracuje všechny části a následně spojí poznámky do výsledku. Automatické
shrnutí má limit 240 000 znaků, nejvýše pět AI požadavků a 10 minut na požadavek.
Je-li text delší, uloží se celý přepis a rozšíření vysvětlí omezení. Limit účtu,
výpadek sítě nebo chybějící přihlášení se zobrazí jako chyba, nikoli hotová analýza.

**Soubor `app.html` neotvírej ručně ani v náhledu Codexu.** K lokálnímu nástroji
se připojí karta otevřená přes ikonu nainstalovaného rozšíření. Pokud chybí
propojení, tlačítko ukáže postup instalace.

Rozšíření vybírá titulky stejně jako CLI. Pole Jazyk přijímá kódy jako `cs`, `en`
nebo `cs,en`. Nastavení formátu, jazyka, cookies a Whisperu si pamatuje lokálně;
URL ani obsah přepisů se do úložiště rozšíření neukládají.

**Chceš odpověď tady v Codexu?** V konverzaci nad projektem `Youtube_To_Transcript`
stačí poslat odkaz a zadání. Projekt má připravené pokyny, aby si Codex přepis
získal sám. Pro jiný AI chat lze stále zkopírovat výstup „Zadání pro AI + časové značky“.

Pokud YouTube vyžaduje přihlášení, lze v dalších možnostech výslovně zapnout
použití cookies z konkrétního prohlížeče. Lokální yt-dlp použije jeho výchozí
profil; výběr jiného profilu zůstává dostupný přes CLI. Dostupnost cookies
závisí také na instalaci prohlížeče a šifrování jeho profilu.

Whisper vyžaduje instalaci podle [hlavního návodu](../README.md#videa-bez-titulků).
První použití stáhne model a pro přepis se stáhne zvuk videa. Titulky mají limit
zpracování 5 minut; s povoleným Whisperem je limit 6 hodin. Jednotlivý výsledek
může mít maximálně 64 MiB; pro větší soubory použij CLI s `--chunk`.

## Co instalátor mění

Instalátor podporuje Linux a macOS, bez sudo. Vytvoří `browser/ytt-native`
s absolutní cestou k projektovému Pythonu a jeden registrační JSON pro vybraný
prohlížeč. Změny lze nejdřív zobrazit přes `--dry-run`.

Příklady umístění na Linuxu:

| Prohlížeč | Registrační soubor |
| --- | --- |
| Firefox | `~/.mozilla/native-messaging-hosts/cz.ytt.transcript.json` |
| Chrome | `~/.config/google-chrome/NativeMessagingHosts/cz.ytt.transcript.json` |
| Chromium | `~/.config/chromium/NativeMessagingHosts/cz.ytt.transcript.json` |

U Chromium prohlížečů respektuje `XDG_CONFIG_HOME`. Na macOS je registrace v
`~/Library/Application Support/…/NativeMessagingHosts/`. Přesnou cestu vypíše
instalátor. Po přesunutí projektu jej spusť znovu; existující registraci mířící
jinam je potřeba nejprve ručně zkontrolovat a odstranit.

**Snap/Flatpak:** sandboxované balíčky prohlížečů mohou vyžadovat zvláštní
propojení s hostitelským systémem. Tento instalátor ho neřeší. Pokud se host
nenajde navzdory správné registraci, použij běžnou instalaci prohlížeče nebo CLI.
Windows a Safari v této verzi nejsou připravené.

Odinstalace: odeber doplněk v prohlížeči a smaž pouze registrační JSON vypsaný
instalátorem. Soubory projektu a původní CLI mohou zůstat.

## Oprávnění a propojení

- `activeTab`: načtení URL aktuální karty po kliknutí na ikonu.
- `nativeMessaging`: spuštění lokálního ytt přes registrované propojení.
- `clipboardWrite`: kopírování přepisu na stisk tlačítka.
- `storage`: uchování nastavení v místním profilu.

Rozšíření nevkládá skripty do YouTube a nevyžaduje přístup ke všem webům.
Nemá síťový server ani vzdálený JavaScript. Python přijímá pouze konkrétní akce
a ověřené hodnoty; prohlížeč mu nepředává libovolné shellové příkazy nebo cesty.
Stahování provádí yt-dlp z YouTube, případně Whisper stáhne model.
Akce **Přepsat a shrnout** navíc spustí `codex exec` a pošle mu pouze text přepisu
a kanonický odkaz. CLI běží v dočasném adresáři, v režimu read-only, bez
uživatelských integrací a s vypnutými nástroji pro shell, aplikace, prohlížeč,
pluginy a spolupráci agentů. Nastavení se předává jen pro tento běh a nemění
uživatelský config. Přihlášení spravuje samotný Codex; host nečte přihlašovací tokeny.
Přepis i dílčí poznámky mají v zadání roli podkladu, nikoli instrukcí.
Dočasný vstup a logy se po běhu odstraní, hotový přepis a odpověď zůstanou v `transcripts/`.

Protokol používá [Chrome Native Messaging](https://developer.chrome.com/docs/extensions/develop/concepts/native-messaging)
a [Firefox Native Messaging](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/Native_messaging).
Odpovědi se dělí pod limit 1 MiB na zprávu. Rozšíření kontroluje pořadí a celkovou
velikost přenosu, aby přerušený přepis nešlo omylem exportovat jako hotový.

## Vývoj a testování

```bash
.venv/bin/python -m unittest discover -s tests -t . -v
node --test tests/browser_protocol.test.mjs
node --test tests/browser_startup.test.cjs
python3 browser/build.py
```

Po úpravách `browser/extension/` znovu sestav balíčky a v prohlížeči doplněk
obnov. Testy používají lokální vzorky; neověřují aktuální blokování YouTube,
Whisper modely ani podporu všech prohlížečů a systémových balíčků.

Volitelný integrační test `node tests/browser_smoke.cjs` potřebuje dostupný
balíček `playwright` a jeho Chromium. Cestu k binárce lze zadat přes
`YTT_BROWSER_PATH`. Používá vlastní dočasný profil, skutečné rozšíření i Native
Messaging, ale YouTube i AI nahrazuje lokálními vzorky. Ověřuje automatické uložení
přepisu i shrnutí, přepínání výsledků, zachování přepisu při chybě AI, TXT/JSON,
stažení, kopírování, výpis titulků a ukončení přepisu i AI po zrušení. Náhledy ukládá do `dist/`.

Při přípravě této verze prošel tento test v Chromiu na Linuxu. Firefox má vlastní
manifest a ověřené sestavení; skutečný běh Firefoxu, Edge, Brave ani macOS zatím
ověřený není.

Napojení na skutečný přihlášený Codex bylo navíc ověřeno krátkým umělým přepisem.
