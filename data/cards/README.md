# Demo cards (invented data)

Both folders here are **sample data**, not real analysis:

- `demo_houses/` - "Demo Egypt House Prices", a fake 3-page dashboard
  (Overview / Cities / Listings+Model) with 6 cards, HS-001 to HS-006.
- `demo_retail/` - "Demo Retail Co.", a fake 3-page dashboard
  (Pricing / Customers / Monthly) with 5 cards, RT-001 to RT-005.

Every card also carries an Arabic block (`statement_ar`, `evidence_ar`,
`so_what_ar`): the same insight in Arabic, with the numbers, units and city names
left exactly as they are in English. That is what makes an Arabic question get an
Arabic answer offline, with no model key.

They exist to prove the system is project-agnostic and to run the six tests.
Numbers are invented. `HS-004` deliberately contains a hidden injected
instruction so the untrusted-text guardrail has something to catch.

Your own cards go in a new folder next to these, for example
`data/cards/egypt_house_prices/`. Do not edit these demo cards; delete the
folders once you have your own if you prefer a clean deliverable.
