# Test conversation for the agent charts (TPC-DS schema)

A conversation to test the charts of the SQL agent (`agent/`, `ui/`) on the **TPC-DS**
schema (scale factor 1, schema `TPCDS`), with the tables and the columns renamed to business
names (`SHOP_RECEIPT_LINES`, `CATALOG_ORDER_LINES`, `ONLINE_ORDER_LINES`, `CALENDAR`,
`PRODUCTS`: see [sql-test-battery.md](sql-test-battery.md#the-tpc-ds-cases)). It is the
companion of the SH conversation ([agent-chart-test-sh.md](agent-chart-test-sh.md)) and
covers the same steps: the agent's choice of chart, the reuse of rows already fetched, a new
query drawn as a chart, a comparison of two dimensions, and the donut with its limits. A
last step tests a donut with too many slices.

Set `[index] schema_owner = "TPCDS"` and its `table_prefix` in `config.toml`, index the
schema with `--hints examples/hints_tpcds_biz.json`, then start the agent. Send the
messages in order, in one conversation. The expected figures were checked on the database
with independent queries. "Sales" is the extended sales price (`EXTENDED_SALES_PRICE`), as
in the test battery: the first message says so, and the agent keeps the same measure in the
next ones. If it uses the net paid amount (`NET_PAID`) instead, the figures differ but the
shapes are the same.

The TPC-DS data are synthetic. Within a year sales are strongly seasonal: they double in
August and peak in November and December. The yearly totals, on the other hand, are almost
the same every year. Two steps below rely on this.

- [English](#english)
- [Italiano](#italiano)

---

## English

### 1. Data to draw (a query, no chart)

> How did the monthly sales of 2001 go for each channel (shop, catalog, online)? Use the
> extended sales price.

Expected: one query over the three sales tables (a `UNION ALL`, or three joins to the
calendar), **36 rows** (3 channels × 12 months), the table, **no chart** (it was not asked
for). All three channels have the same pattern: lowest in February, about 2.2 times more in
August than in July, highest in December.

| Channel | Worst month | July | August | Best month |
|---|---|---:|---:|---|
| Shop | February, 45,813,651.61 | 51,559,919.31 | 112,481,009.74 | December, 172,327,809.19 |
| Catalog | February, 32,595,639.91 | 35,905,698.79 | 79,615,209.24 | December, 124,707,835.58 |
| Online | February, 17,497,902.75 | 18,335,204.64 | 39,589,589.09 | December, 64,409,569.79 |

### 2. Chart chosen by the agent, on the same rows

> Choose the most suitable chart for these data

Expected: **no query**, only the "Chart ready" step; **lines**, x = month, y = sales,
series = channel (3 lines and a legend). The three lines are flat until July, jump in August
and climb to December; Shop is always on top, Online always at the bottom.

### 3. A chart that needs new data

> Show in a chart the share of each channel in the total of 2001

Expected: a new query aggregated by channel (3 rows), then **bars** (the agent does not
choose a donut by itself), ideally sorted. Total 2,121,382,625.55:

| Channel | Sales 2001 | Share |
|---|---:|---:|
| Shop | 1,019,954,026.32 | 48.08% |
| Catalog | 728,338,077.54 | 34.33% |
| Online | 373,090,521.69 | 17.59% |

### 4. Two dimensions compared

> Compare in a chart the sales by channel from 1999 to 2002

Expected: a query with **12 rows**, then grouped bars (year on x and series = channel, or
the other way round) or lines:

| Channel | 1999 | 2000 | 2001 | 2002 |
|---|---:|---:|---:|---:|
| Shop | 1,018,198,203.95 | 1,037,897,359.43 | 1,019,954,026.32 | 1,024,805,506.63 |
| Catalog | 728,149,384.31 | 730,346,931.97 | 728,338,077.54 | 725,802,249.84 |
| Online | 364,264,796.21 | 361,901,646.20 | 373,090,521.69 | 365,010,650.37 |

From one year to the next every channel changes by about 3% at most: the chart must
show three level series, with the axis starting at zero (no zoomed axis that turns a 2%
change into a cliff). If the agent comments on a trend, it should say the totals are stable.
2003 has only a few days of data: if the agent includes it by itself, it should say so.

### 5. A donut that does not fit the data

> Make it a pie chart

Expected: **no chart as a donut**. The rows are four wholes (one per year), not the parts
of one whole, and 12 slices are more than a donut allows (6): the agent explains it in one
sentence and keeps the bars, or proposes stacked bars. If it tries the donut, the tool
rejects it ("Chart not drawn" in the left panel) and the agent falls back to a valid
chart. No new query.

### 6. A donut that fits

> And a pie chart of the shares by channel

Expected: **a donut from the rows of step 3**, with no new query: 3 slices with the shares
written beside them (48.1%, 34.3%, 17.6%) and the legend in the same order as the slices.

### 7. A donut with too many slices

> And a pie chart of the 2001 shop sales by product category

Expected: a new query by category, then **bars, not a donut**: there are 10 categories (11
if the products without a category are kept), more than the 6 slices of a donut. The agent
says so in one sentence. The categories are close to each other (from 97.8 to 106.7
million): Music is first with 106,743,278.77, Jewelry last with 97,841,594.70; the products
without a category, if shown, have 2,197,849.10.

### Also check in the UI

- the tooltip on hover (text in the text color, a colored dot for the series);
- the **Table** button, which shows the rows of the chart;
- **Copy** (the chart as an image, to paste into a slide) and the **PNG** download;
- large numbers: the y axis of steps 1 to 4 reaches hundreds of millions and one billion,
  and its labels must stay short and readable.

---

## Italiano

### 1. I dati da rappresentare (query, nessun grafico)

> Come sono andate le vendite mensili del 2001 per ciascun canale (negozio, catalogo,
> online)? Usa il prezzo di vendita esteso.

Atteso: una query sulle tre tabelle delle vendite (una `UNION ALL`, o tre join con il
calendario), **36 righe** (3 canali × 12 mesi), la tabella, **nessun grafico** (non è stato
chiesto). I tre canali hanno lo stesso andamento: minimo a febbraio, ad agosto circa 2,2
volte luglio, massimo a dicembre.

| Canale | Mese peggiore | Luglio | Agosto | Mese migliore |
|---|---|---:|---:|---|
| Negozio | febbraio, 45.813.651,61 | 51.559.919,31 | 112.481.009,74 | dicembre, 172.327.809,19 |
| Catalogo | febbraio, 32.595.639,91 | 35.905.698,79 | 79.615.209,24 | dicembre, 124.707.835,58 |
| Online | febbraio, 17.497.902,75 | 18.335.204,64 | 39.589.589,09 | dicembre, 64.409.569,79 |

### 2. Grafico scelto dall'agent, sugli stessi dati

> Scegli tu il grafico più adatto per questi dati

Atteso: **nessuna query**, solo il passo "Chart ready"; **linee**, x = mese, y = vendite,
serie = canale (3 linee e la legenda). Le tre linee sono piatte fino a luglio, salgono di
colpo ad agosto e crescono fino a dicembre; il negozio è sempre in alto, l'online sempre in
basso.

### 3. Grafico che richiede dati nuovi

> Mostrami in un grafico la quota di ogni canale sul totale del 2001

Atteso: una nuova query aggregata per canale (3 righe), poi **barre** (l'agent non sceglie
la ciambella da solo), meglio se ordinate. Totale 2.121.382.625,55:

| Canale | Vendite 2001 | Quota |
|---|---:|---:|
| Negozio | 1.019.954.026,32 | 48,08% |
| Catalogo | 728.338.077,54 | 34,33% |
| Online | 373.090.521,69 | 17,59% |

### 4. Due dimensioni a confronto

> Confronta con un grafico le vendite per canale dal 1999 al 2002

Atteso: una query con **12 righe**, poi barre raggruppate (anno sull'asse x e serie =
canale, o viceversa) oppure linee:

| Canale | 1999 | 2000 | 2001 | 2002 |
|---|---:|---:|---:|---:|
| Negozio | 1.018.198.203,95 | 1.037.897.359,43 | 1.019.954.026,32 | 1.024.805.506,63 |
| Catalogo | 728.149.384,31 | 730.346.931,97 | 728.338.077,54 | 725.802.249,84 |
| Online | 364.264.796,21 | 361.901.646,20 | 373.090.521,69 | 365.010.650,37 |

Da un anno all'altro ogni canale cambia al massimo del 3% circa: il grafico deve
mostrare tre serie quasi piatte, con l'asse che parte da zero (nessun asse ingrandito che
trasforma un 2% in un crollo). Se l'agent commenta l'andamento, deve dire che i totali
sono stabili. Il 2003 ha dati solo per pochi giorni: se l'agent lo include di sua
iniziativa, deve dirlo.

### 5. Una ciambella che non va bene per i dati

> Fammelo a torta

Atteso: **nessuna ciambella**. Le righe sono quattro totali (uno per anno), non le parti di
un solo totale, e 12 fette sono più di quante ne ammetta una ciambella (6): l'agent lo
spiega in una frase e tiene le barre, oppure propone le barre in pila. Se prova la
ciambella, il tool la respinge ("Chart not drawn" nel pannello a sinistra) e l'agent ripiega
su un grafico valido. Nessuna nuova query.

### 6. Una ciambella che va bene

> E una torta delle quote per canale

Atteso: **una ciambella dalle righe del passaggio 3**, senza nuova query: 3 fette con le
quote scritte accanto (48,1%, 34,3%, 17,6%) e la legenda nello stesso ordine delle fette.

### 7. Una ciambella con troppe fette

> E una torta delle vendite in negozio del 2001 per categoria di prodotto

Atteso: una nuova query per categoria, poi **barre, non una ciambella**: le categorie sono
10 (11 se si tengono i prodotti senza categoria), più delle 6 fette di una ciambella.
L'agent lo dice in una frase. Le categorie sono vicine tra loro (da 97,8 a 106,7 milioni):
prima Music con 106.743.278,77, ultima Jewelry con 97.841.594,70; i prodotti senza
categoria, se mostrati, hanno 2.197.849,10.

### Da controllare anche nella UI

- il tooltip al passaggio del mouse (testo nel colore del testo, un pallino colorato per la
  serie);
- il pulsante **Table**, che mostra le righe del grafico;
- **Copy** (il grafico come immagine, da incollare in una slide) e il download **PNG**;
- i numeri grandi: l'asse y dei passaggi da 1 a 4 arriva a centinaia di milioni e al
  miliardo, e le sue etichette devono restare brevi e leggibili.
