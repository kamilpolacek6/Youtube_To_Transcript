# ytt — YouTube → přepis

Malý nástroj, který z YouTube videa vytáhne titulky a udělá z nich čitelný přepis
s časovými značkami, připravený k vložení do AI chatu — typicky proto, aby sis
nechal video shrnout nebo si **ověřil tvrzení, která v něm padla**.

Postavené na `yt-dlp` (jediná věc, která dlouhodobě drží krok se změnami YouTube),
přepis běží lokálně v projektovém `.venv`. Rozšíření umí navíc poslat hotový přepis
do tvého Codexu a automaticky získat shrnutí, bez dalšího API klíče.

---

## Instalace

```bash
cd ~/Desktop/Youtube_To_Transcript
./install.sh
```

Vytvoří `.venv/` a nainstaluje `yt-dlp`. **Sudo není potřeba.**

Aktualizace `yt-dlp` (dělej, když YouTube něco zase změní):

```bash
./install.sh
```

## Použití

### Rovnou se zeptat v Codexu

V konverzaci otevřené nad tímto projektem stačí poslat YouTube odkaz a zadání:

> Shrň česky toto video a přidej časové značky: https://www.youtube.com/watch?v=…

Nebo:

> Ověř hlavní tvrzení v tomto videu a přilož zdroje: https://www.youtube.com/watch?v=…

Codex má v [pokynech projektu](AGENTS.md) postup, podle kterého si přepis získá
místním `ytt` a rovnou připraví odpověď. Nemusíš předem otevírat rozšíření,
generovat přepis ani ukládat či přikládat soubor. Získání titulků stále závisí
na dostupnosti videa a přístupu k YouTube; případné chyby se řeší při zpracování.
Pokyny se vztahují na tento projekt, ne automaticky na libovolný webový AI chat.

### Rozšíření prohlížeče

Projekt má také první verzi rozšíření pro Chrome/Chromium, Edge, Brave a Firefox:
**ikona u otevřeného videa → Přepsat a shrnout → hotové shrnutí a zpětná vazba.**
Adresa se převezme sama, přepis i odpověď AI se automaticky uloží do `transcripts/`
a zobrazí v rozšíření. AI využívá přihlášení a limity tvého Codexu; přepis se
odešle do OpenAI. K dispozici zůstává také samotný přepis bez AI.
Používá tento lokální nástroj, včetně volitelného Whisperu.
Sestavení, jednorázové propojení a načtení rozšíření popisuje
[návod v browser/README.md](browser/README.md).

### Příkazová řádka

```bash
./ytt "https://www.youtube.com/watch?v=VIDEO_ID"
```

Přepis se uloží do složky `transcripts/` **vedle programu** (ne do adresáře,
ze kterého ho spouštíš) jako `<id>_<název>.txt`. Jinam přes `-d`. Bere URL i holé video ID,
`youtu.be/…`, `/shorts/…`, `/live/…`, `/embed/…` i odkazy s `&list=…`.

### Na co se to hodí nejvíc

```bash
./ytt --format prompt --stdout URL
```

Vypíše přepis včetně hlavičky (kanál, datum, délka) a krátkého zadání pro AI:
shrň tvrzení, označ, co je ověřitelné / sporné / nepřesné, a ke každému bodu
uveď časovou značku. Rovnou to zkopíruj do chatu.

Do schránky jedním příkazem:

```bash
./ytt --format prompt --stdout URL | xclip -selection clipboard
```

### Další příkazy

```bash
./ytt --list URL                 # jaké titulky video vůbec má
./ytt --format prose URL         # plynulý text bez časových značek
./ytt --format json URL          # strukturovaně (segmenty + odstavce + metadata)
./ytt --format srt URL           # titulky do přehrávače
./ytt --chunk 12000 URL          # dlouhé video na části po ~12 000 znacích
                                 # (u json/srt vyjdou soubory větší o režii formátu;
                                 #  SRT se dá chunkovat jen do souborů, ne na stdout)
./ytt --lang cs URL              # vynutit jazyk titulků
./ytt URL1 URL2 URL3             # víc videí najednou
```

## Časové značky a metadata

Výstup záměrně obsahuje `[HH:MM:SS]` u každého odstavce a hlavičku s datem
publikace. Když se ptáš AI na ověření faktů, chceš zpátky odpověď typu
*„v 42:15 tvrdí X, což odporuje Y"* — a chceš si to ve videu umět najít.
Datum publikace je důležité u všeho, co se tváří jako „aktuální".

## Videa bez titulků

Když video titulky nemá, nástroj to řekne a nabídne lokální přepis zvuku
(Whisper na CPU — funguje, ale je pomalý):

```bash
.venv/bin/pip install -r requirements-whisper.txt
./ytt --whisper URL
./ytt --whisper --whisper-model medium --whisper-lang cs URL   # přesnější, pomalejší
```

Modely: `tiny` → `base` → `small` (výchozí) → `medium` → `large-v3`.
Potřebuje `ffmpeg` (už ho v systému máš).

## Když YouTube dělá potíže

Nástroj typické chyby od YouTube překládá na radu, co s tím — omezení kvůli
příliš mnoha požadavkům (HTTP 429), „Sign in to confirm you're not a bot",
soukromé video, obsah jen pro členy kanálu, geoblok. Ve většině případů pomůže
půjčit si cookies z prohlížeče, kde jsi přihlášený:

```bash
./ytt --cookies-from-browser firefox URL
```

Když stahuješ hodně videí po sobě, YouTube tě může dočasně přibrzdit (429) —
pak stačí pár minut počkat. Součástí instalace je `curl_cffi`, díky kterému se
`yt-dlp` umí tvářit jako běžný prohlížeč, což počet blokací výrazně snižuje.

## Jak se vybírají titulky

- **Ruční** (lidské) titulky mají přednost před automatickými.
- U ručních vyhrává tvůj preferovaný jazyk (`--prefer cs,sk,en`) — lidský překlad je dobrý.
- U **automatických** vyhrává *původní jazyk videa*. Automaticky přeložené
  titulky jsou totiž degradované dvakrát (rozpoznání řeči + strojový překlad),
  což je pro ověřování faktů riskantní. Přeložené si vyžádáš přes `--lang cs`.

Přednost má formát `json3`. Automatické titulky ve `vtt` mohou mít „rolling
window" — další titulek opakuje konec předchozího, někdy bez nového textu.
Záložní parser VTT/SRT odstraňuje částečné i celé opakované okno jen u
automatických titulků, mezi sousedními titulky, které na sebe časově navazují.
Opakování po pauze zůstává zachováno. Ruční titulky, JSON3 a výsledky Whisperu
se podle stejného textu neslučují.
U automatických VTT/SRT to znamená vědomý kompromis: několik stejných
navazujících titulků bez pauzy se sloučí i tehdy, když jde o opakovaný refrén.

Záložní čtení VTT/SRT podporuje časové značky s hodinami i bez nich, toleruje
chybějící mezery kolem šipky a 1–3 desetinná místa. Desetinná část je povinná,
aby rozvrhy jako `10:30 --> 11:00 program` zůstaly textem. Parser vynechává
identifikátory, komentáře a stylování. TTML/DFXP převádí pomocí již instalovaného
`yt-dlp`. Neúspěšné stažení nebo nedokončený soubor `.part` skončí chybou;
neúplný přepis se neoznámí jako hotový.

### Jak vznikají odstavce

Automatické titulky nemají interpunkci ani hranice vět, takže text je potřeba
rozdělit uměle. U **ručních** titulků se dělí podle pauz v řeči (`--gap`,
výchozí 2 s). U **automatických** to nejde: YouTube v nich pauzy vůbec
nezaznamenává — na testovaném českém videu měla deklarovaná délka přesah do
následujícího titulku u 99,8 % případů a největší skutečná mezera byla 1,4 s.
Tam tedy odstavce vznikají podle délky: `--para-chars` (výchozí 700 znaků)
a `--para-secs` (výchozí 60 s). U ručních titulků se navíc dělí při změně
mluvčího, pokud ji titulky značí přes `>>`.

Délky titulků se navíc zkracují tak, aby nepřesahovaly do dalšího. Bez toho
by se v SRT překrývalo skoro 100 % titulků.

## Poznámky

- `./ytt --help` vypíše všechny přepínače.
- Když video ID začíná pomlčkou, napiš před něj `--`:
  `./ytt -- -AbCdEfGhIj` (jinak si ho vezme parser přepínačů).
- Víc URL najednou s vlastním `-o`: ke jménu se přidá video ID, aby se
  přepisy nepřepsaly navzájem.
- `--chunk` jde kombinovat s libovolným `--format`: části se renderují
  ve zvoleném formátu (JSON části nesou `meta.part`/`meta.parts`, SRT části
  mají vlastní číslování od 1, `prompt` má zadání pro AI v každé části).
- Přepis dlouhého podcastu může mít stovky tisíc znaků — na konci se vypíše
  počet znaků; když se to do chatu nevejde, použij `--chunk`.
- Stahují se jen titulky (pár kB), ne video.
- Přepisy v `transcripts/` a `.venv/` jsou v `.gitignore`.

## Soubory

| Soubor | K čemu |
|---|---|
| `ytt` | spouštěcí obálka (použij tuhle) |
| `ytt.py` | vlastní program |
| `install.sh` | vytvoří `.venv`, nainstaluje `yt-dlp` |
| `requirements.txt` | `yt-dlp` |
| `requirements-whisper.txt` | volitelné, jen pro `--whisper` |
| `transcripts/` | sem padají výstupy |
| `tests/` | regresní testy zpracování titulků a CLI |
| `browser/` | rozšíření prohlížeče, sestavení a lokální propojení |

## Testy

Po instalaci spusť z adresáře projektu:

```bash
.venv/bin/python -m unittest discover -s tests -t . -v
```

Testy používají lokální vzorky, nestahují videa ani modely. Ověřují zachování
textu, záložní formáty, chyby stahování, výběr jazyků, exporty, dělení souborů
a ukončení při zavření výstupní roury. Přesnost Whisperu a aktuální dostupnost
titulků na YouTube tím ověřeny nejsou.
