# Test conversation for the agent charts (SH schema)

A conversation to test the charts of the SQL agent (`agent/`, `ui/`) on the Oracle **SH**
sample schema. It covers the agent's choice of chart, the reuse of rows already fetched, a
new query drawn as a chart, a comparison of two dimensions, and the donut with its limits.

Send the messages in order, in one conversation. The expected figures were checked on the
database with independent queries.

- [English](#english)
- [Italiano](#italiano)

---

## English

### 1. Data to draw (a query, no chart)

> How did the monthly revenue of 2000 go for each product category?

Expected: one query, **60 rows** (5 categories × 12 months), the table, **no chart** (it
was not asked for). Peaks and lows:

| Category | Best month | Worst month |
|---|---|---|
| Electronics | September, 691,448.94 | February, 242,416.38 |
| Peripherals and Accessories | January, 684,121.10 | December, 431,921.42 |
| Hardware | February, 506,461.92 | October, 245,922.20 |
| Photo | December, 415,551.15 | January, 309,725.39 |
| Software/Other | October, 320,472.70 | December, 230,285.09 |

### 2. Chart chosen by the agent, on the same rows

> Choose the most suitable chart for these data

Expected: **no query**, only the "Chart ready" step; **lines**, x = month, y = revenue,
series = category (5 lines and a legend). Electronics has the widest curve (242k in
February, 691k in September).

### 3. A chart that needs new data

> Show in a chart the share of each category in the total of 2000

Expected: a new query aggregated by category, then **bars** (the agent does not choose a
donut by itself), ideally sorted. Total 23,765,506.62:

| Category | Revenue 2000 | Share |
|---|---:|---:|
| Peripherals and Accessories | 6,464,786.22 | 27.20% |
| Electronics | 5,200,605.88 | 21.88% |
| Hardware | 4,336,456.40 | 18.25% |
| Photo | 4,329,248.89 | 18.22% |
| Software/Other | 3,434,409.23 | 14.45% |

Hardware and Photo are almost equal: the bars must show them level.

### 4. Two dimensions compared

> Compare in a chart the revenue by channel in 1999, 2000 and 2001

Expected: a query with **9 rows**, then grouped bars (year on x and series = channel, or the
other way round) or lines:

| Channel | 1999 | 2000 | 2001 |
|---|---:|---:|---:|
| Direct Sales | 14,659,673.18 | 14,257,425.85 | 13,388,435.36 |
| Partners | 5,307,716.42 | 7,626,104.01 | 8,038,529.96 |
| Internet | 2,252,558.06 | 1,881,976.76 | 6,709,496.66 |

Direct Sales falls every year, Partners grows, Internet nearly quadruples in 2001 after a
dip in 2000.

### 5. A donut that does not fit the data

> Make it a pie chart

Expected: **no chart as a donut**. The rows are three wholes (one per year), not the parts of
one whole: the agent explains it in one sentence and keeps the bars, or proposes stacked
bars. If it tries the donut, the tool rejects it ("Chart not drawn" in the left panel) and
the agent falls back to a valid chart. No new query.

### 6. A donut that fits

> And a pie chart of the shares by category

Expected: **a donut from the rows of step 3**, with no new query: 5 slices with the shares
written beside them (27.2%, 21.9%, 18.2%, 18.2%, 14.5%) and the legend in the same order as
the slices.

### Also check in the UI

- the tooltip on hover (text in the text color, a colored dot for the series);
- the **Table** button, which shows the rows of the chart;
- **Copy** (the chart as an image, to paste into a slide) and the **PNG** download.

---

## Italiano

### 1. I dati da rappresentare (query, nessun grafico)

> Come sono andati i ricavi mensili del 2000 per categoria di prodotto?

Atteso: una query, **60 righe** (5 categorie × 12 mesi), la tabella, **nessun grafico** (non
è stato chiesto). Picchi e minimi:

| Categoria | Mese migliore | Mese peggiore |
|---|---|---|
| Electronics | settembre, 691.448,94 | febbraio, 242.416,38 |
| Peripherals and Accessories | gennaio, 684.121,10 | dicembre, 431.921,42 |
| Hardware | febbraio, 506.461,92 | ottobre, 245.922,20 |
| Photo | dicembre, 415.551,15 | gennaio, 309.725,39 |
| Software/Other | ottobre, 320.472,70 | dicembre, 230.285,09 |

### 2. Grafico scelto dall'agent, sugli stessi dati

> Scegli tu il grafico più adatto per questi dati

Atteso: **nessuna query**, solo il passo "Chart ready"; **linee**, x = mese, y = ricavi,
serie = categoria (5 linee e la legenda). Electronics ha la curva più ampia (242k a
febbraio, 691k a settembre).

### 3. Grafico che richiede dati nuovi

> Mostrami in un grafico la quota di ogni categoria sul totale del 2000

Atteso: una nuova query aggregata per categoria, poi **barre** (l'agent non sceglie la
ciambella da solo), meglio se ordinate. Totale 23.765.506,62:

| Categoria | Ricavi 2000 | Quota |
|---|---:|---:|
| Peripherals and Accessories | 6.464.786,22 | 27,20% |
| Electronics | 5.200.605,88 | 21,88% |
| Hardware | 4.336.456,40 | 18,25% |
| Photo | 4.329.248,89 | 18,22% |
| Software/Other | 3.434.409,23 | 14,45% |

Hardware e Photo sono quasi uguali: le barre devono mostrarli alla pari.

### 4. Due dimensioni a confronto

> Confronta con un grafico i ricavi per canale nel 1999, 2000 e 2001

Atteso: una query con **9 righe**, poi barre raggruppate (anno sull'asse x e serie =
canale, o viceversa) oppure linee:

| Canale | 1999 | 2000 | 2001 |
|---|---:|---:|---:|
| Direct Sales | 14.659.673,18 | 14.257.425,85 | 13.388.435,36 |
| Partners | 5.307.716,42 | 7.626.104,01 | 8.038.529,96 |
| Internet | 2.252.558,06 | 1.881.976,76 | 6.709.496,66 |

Direct Sales cala ogni anno, Partners cresce, Internet quasi quadruplica nel 2001 dopo un
calo nel 2000.

### 5. Una ciambella che non va bene per i dati

> Fammelo a torta

Atteso: **nessuna ciambella**. Le righe sono tre totali (uno per anno), non le parti di un
solo totale: l'agent lo spiega in una frase e tiene le barre, oppure propone le barre in
pila. Se prova la ciambella, il tool la respinge ("Chart not drawn" nel pannello a sinistra)
e l'agent ripiega su un grafico valido. Nessuna nuova query.

### 6. Una ciambella che va bene

> E una torta delle quote per categoria

Atteso: **una ciambella dalle righe del passaggio 3**, senza nuova query: 5 fette con le
quote scritte accanto (27,2%, 21,9%, 18,2%, 18,2%, 14,5%) e la legenda nello stesso ordine
delle fette.

### Da controllare anche nella UI

- il tooltip al passaggio del mouse (testo nel colore del testo, un pallino colorato per la
  serie);
- il pulsante **Table**, che mostra le righe del grafico;
- **Copy** (il grafico come immagine, da incollare in una slide) e il download **PNG**.
