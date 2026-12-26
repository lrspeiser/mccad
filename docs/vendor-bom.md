# Bill of materials and vendor worksheet

[Watch the parts walkthrough](https://outpace.is/#bom) · [Continue to the assembly guide](https://outpace.is/#assembly)

Outpace builds a rollup from the actual occurrences in an accepted native assembly or a checked STEP export. Make, buy and stockroom assignments stay tied to the part definitions. The vendor worksheet accounts for the batch size, on-hand pieces, pack size, minimum orders and pack multiples. It carries source dates, currency, stock and delivery information, and review flags. [Watch the fixture replay](../examples/milestones/29-vendor-bom.mp4) · [Download the STEP and purchasing files](../examples/sensor-fixture-purchasing.zip)

| Operation | MCP | HTTP |
|---|---|---|
| Search local supplier references | `catalog_search` | `POST /v2/catalog/search` |
| Read one local part reference | `catalog_part_get` | `POST /v2/catalog/part` |
| Read a local or authorized McMaster-Carr offer | `catalog_offer` | `POST /v2/catalog/offer` |
| Preview native sourcing assignments | `catalog_lock` | `POST /v2/catalog/lock` |
| Generate exact BOM and worksheets | `bom_generate` | `POST /v2/bom/generate` |
| Compare signed BOMs | `bom_compare` | `POST /v2/bom/compare` |
| Export the vendor worksheet from a signed BOM | `order_list_export` | `POST /v2/bom/order-list` |

## Lock parts and take off quantities

Use a `catalog_lock` preview to assign offers, approved alternates, stockroom references and fabrication stock. It pins the native part fingerprint alongside each choice. Accept the preview using the normal `change_commit` workflow. A later quantity change uses the same offer when the part definition still matches. When the geometry fingerprint changes, the BOM flags the stale assignment and holds its affected order demand for review.

Native bills read the accepted procurement metadata by default. Imported bills can take declared assignments keyed by a definition reference or exact occurrence ID from the checked assembly tree. An occurrence assignment covers all instances of the same definition. The bill also accepts explicitly declared extras such as consumables. Candidate alternates stay on the sourcing record for review. A substitute requires an explicit new selection.

Here is a request for a batch of six native assemblies.

```json
{
  "source": {
    "kind": "native",
    "project": "sensor-fixture-sourcing",
    "revision": "<accepted SHA-256 revision>"
  },
  "batch": 6,
  "inventory": [
    {"vendor": "gobilda", "sku": "2800-0004-0012", "pieces": 2}
  ]
}
```

The fixture example adds a fifth mount. Six fixtures go from 24 to 30 screws. With two on hand, the worksheet increases from one pack of 25 to two, leaving 22 new spare screws. Outpace also detects that both plate drawings have a changed hole pattern and requires the plate stock assignments to be checked again. Identical rectangular blanks share a stock takeoff. Different blank sizes use separate sheet-layout calculations.

```sh
cargo build --locked --release
python -m examples.vendor_bom /tmp/mccad-vendor-bom
```

The artifact contains `bom.json`, `bom.csv`, `occurrences.csv`, `make-list.csv`, `stock-plan.csv`, `order-list.csv` and the checked STEP. `bom_compare` shows quantity, geometry, source, order and observed cost changes. `order_list_export` uses the signed quantities from the selected BOM. Rows with stale pricing, uncertain order units, missing availability, conflicting offers or shortages carry their reason in the worksheet. Subtotals use the priced rows and retain their original currency. Stockroom assignments require quantity confirmation. Exchange models without density preserve a count of parts with unknown mass.

In the Mac app, open a **BOM review** and select **Buy list**. It shows the needed pieces, on-hand count, supplier link and proposed pack quantity. Click a linked part or purchase line to highlight the corresponding instances. **Show BOM CSV** and **Show order CSV** reveal the verified files. CAD Chat can search local references, preview sourcing and regenerate a BOM on the attached native revision.

## Authorized McMaster-Carr access

The official Product Information API requires an approved customer's client certificate and authorization session. It returns information only for products that account has already subscribed to. Outpace's opt-in path uses a local PEM certificate, any separate PEM key, and a valid bearer session token. [McMaster-Carr API documentation](https://www.mcmaster.com/help/api)

Configure `MCCAD_MCMASTER_CERT`, `MCCAD_MCMASTER_TOKEN` and, when applicable, `MCCAD_MCMASTER_CERT_KEY`, `MCCAD_MCMASTER_CERT_PASSWORD` and `MCCAD_MCMASTER_CURRENCY` in the authorized local or dedicated service environment. Request `catalog_offer` with `vendor: "mcmaster"` and `source: "authorized_mcmaster"`. The read adapter returns the vendor's price tiers. It calculates an estimated unit price only for an explicit one-piece price with a configured currency. The worksheet leaves other order units and availability for review. This demo uses the offline catalog path. Live account and per-project credential validation remain open.
