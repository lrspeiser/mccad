# Approved parts, offers and CAD models

A manufacturer's component definition, a distributor's offer and a downloaded shape have different revision and access rules. Keep all three. An optimizer should operate on a frozen, authorized subset without making supplier calls from individual trials.

## Integration choices

| Channel | Strength | Limitation and policy |
|---|---|---|
| [McMaster-Carr Product Information API](https://www.mcmaster.com/help/api) | Known mechanical SKU, product attributes, price, CAD and data sheet links when available. | Approved customers, client certificate, login, bearer token and subscribed products. Subscription and download limits apply. Use known permitted part numbers. Do not design around bulk public search. |
| [DigiKey Product Information V4](https://developer.digikey.com/products/product-information-v4/productsearch) | Electronic part search, manufacturer identity, product information, packaging and pricing. | Application credentials, regional context, quantity breaks and availability timestamps matter. Reconcile suffixes and packaging before substituting a component. |
| [Mouser Search API](https://api.mouser.com/api/docs/ui/index?urls.primaryName=api%2Fdocs%2FV2) | Second electronic channel with manufacturer and part-number matching. | Different fields, credentials and usage constraints. Validate part identity against manufacturer records. |
| Approved ERP, distributor export or internal CSV | Reproducibility, private pricing, inventory, internal part IDs and procurement rules. | Requires a refresh owner, permitted-use metadata and unit normalization. Quarantine stale, incomplete and duplicate rows. |
| Manufacturer models and internal parametric families | Authoritative interfaces when drawings and revisions are available. Internal models can be simplified for search. | A part number can have several variants. Validate drawings, datum, tolerances, mass and redistribution rights per asset. |

Only a synthetic local catalog is wired into the example search. [The private McMaster adapter](../mccad/mcmaster.py) implements read-only product and listed CAD retrieval with a narrow SKU and path subset. [Mock tests](../tests/test_catalog.py) cover allowed requests, blocked paths and redacted errors. Live account access, pricing, subscriptions, vendor-specific field mapping and entitlement enforcement are outstanding.

### McMaster-Carr integration sequence

1. Confirm the intended customer, applications and rights with [integration support](https://www.mcmaster.com/integrationsupport/). Review the current [standard terms](https://www.mcmaster.com/termsandconditions) and any written agreement. Among other restrictions, the standard terms address automated collection, competitive comparison, redistribution and AI training or fine-tuning. Separate permission to fetch a model from permission to store, transform, transmit to an agent, compare, train or publish.
2. A private broker holds the certificate and credentials. Follow the [API protocol](https://www.mcmaster.com/help/api) for `POST /v1/login`, bearer token renewal and logout. Pass a verified client-certificate SSL context plus the short-lived token into `connection`. Keep all secrets and raw vendor replies out of MCP transcripts, public repositories and worker images.
3. Use an approved part-number list. Adding a product changes the subscription and consumes quota. Put that operation in a separately authorized service. The read adapter cannot subscribe, remove products or place an order.
4. Use `GET /v1/products/{partNumber}` for subscribed items. Fetch prices separately when allowed. Resolve CAD files from returned relative links within the supplier origin, with strict file and size policies. The pilot accepts a subset of encodings and fails closed on unsupported paths. Rate-limit by account, coalesce duplicate requests and delay retries on throttling. Never retry a login loop on invalid credentials.
5. On missing access record `unavailable`. On discontinuation keep historical identity and request a substitute review. Parse models in quarantine. Verify units, thread convention, bounding box, mating interfaces and revision against authorized specifications. Reject a wrong configuration. Treat a simplified screw thread as a clearance proxy.
6. Persist only authorized fields, with expiry, usage scope and deletion policy. Where retention is restricted, keep permitted references and flag when a historic build cannot be reproduced. Prevent prohibited assets from entering public packages, model prompts and training sets. Mechanical and electrical suppliers must each have their own permission checks.

## Schema and selection

| Record | Essential fields |
|---|---|
| Part revision | Internal ID, manufacturer and MPN with suffix, variant, material/finish, toleranced functional dimensions, interfaces, measured mass and source, compliance evidence, approved use cases |
| Offer | Provider, seller SKU and packaging, region, currency, quantity break, pack size, minimum, lead time, stock, quote time and expiry, supplier restrictions |
| Asset | Type, digest, revision, URI, units, coordinate alignment, detail level, model or drawing date, parsed bounds, quality checks, allowed operations and retention |
| Substitution | From and to revisions, qualified conditions, interface differences, required retests and evidence IDs. Never infer interchangeability from similar names. |
| BOM occurrence | Revision and occurrence ID, quantity, assembly variant, installed or spare, purchased or fabricated, selected offer and exceptions |

**Resolve** by compatible fit, function, material, electrical rating, footprint, pin ordering, temperature range, lifecycle and allowed region before cost ranking. Convert package quantities to actual purchased units. For demand `q`, minimum `m` and pack size `p`, order quantity for cost modeling is `p × ceil(max(q,m)/p)`. Apply eligible price breaks to the purchased quantity, flag missing quotes, and include fabrication, scrap, tooling amortization, assembly and permitted freight estimates separately.

**Freeze** a lock of approved revisions and price timestamps per study. An overnight price refresh creates a new ranking with explicit changes. A new footprint, stack height, pin map, load rating or material forces a design revision and reruns affected tests. Define a second-source scenario and report the least expensive qualified fallback only when the relevant contracts permit that comparison. Purchasing is a separate system.
