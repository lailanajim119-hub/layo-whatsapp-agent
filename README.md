# Layo Accessoires — Agent WhatsApp

Agent automatique li kayjawb lclients f WhatsApp b drija (b nafs style dyal l'équipe), kaysift tsawer/videos dyal montres, kay2ked commandes, w kaysift message automatique mnin tji commande men site WooCommerce.

## Fichiers
- `app.py` — serveur (webhooks WhatsApp + WooCommerce)
- `agent.py` — Claude + tools (tsawer, commande, dewwez l bnadem)
- `system_prompt.md` — kifach kayhder l'agent (tjbed men 197 mo7adata 7a9i9iya)
- `catalog_sync.py` + `catalog_extra.json` — catalogue men WooCommerce + ma3loumat zayda
- `whatsapp.py` — 360dialog / Meta API
- `transcribe.py` — vocal → ktaba
- `TEMPLATE_META.md` — template dyal confirmation commande

## Endpoints
- `POST /webhook/whatsapp?token=...` — 360dialog
- `POST /webhook/woocommerce` — WooCommerce (Commande créée)
- `POST /admin/setup-webhook` (header `x-admin-key`) — kay9ad webhook f 360dialog
- `POST /admin/human/{phone}` / `POST /admin/bot/{phone}` — t7ebbes / trejje3 l'agent m3a client

## Variables
Chouf `env.example`. F Railway: Variables. `DB_PATH=/data/data.db` (volume f /data).
