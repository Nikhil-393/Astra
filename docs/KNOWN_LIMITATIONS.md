# ASTRA-X Known Limitations

## Research status

ASTRA-X is a simulation-only academic research prototype. It is not flight-ready, flight-certified or validated against real spacecraft telemetry.

## Dataset and ML

- The 103-run training dataset is synthetic.
- Complete-run chronological grouping is implemented, but class support is uneven.
- Future-fault F1 was zero for all four held-out subsystem risk models.
- Diagnosis is single-label.
- Some rare fault classes have weak test support.
- LSTM experiments were not run because PyTorch is unavailable.
- No final-experiment model was automatically activated.

## FDIR

- No live mission has yet demonstrated an objective-based `VERIFIED` recovery.
- Unit tests demonstrate successful objective verification for synthetic healthy restoration.
- The live communication packet-loss trial remained `FAILED` at approximately 0.05 packet delivery against a lower bound of approximately 0.989.
- Power and thermal live approval trials were blocked by diagnosis confidence or execution-state constraints.

## Infrastructure

- Docker is not installed in the current environment.
- A PostgreSQL server/client is not available for live validation.
- PostgreSQL compatibility is code/configuration-level only until executed.
- WebSocket subprotocol authentication was implemented after the final browser pass and requires an additional browser validation pass.
- SQLAlchemy SQLite restart handling was executed on a database copy.

## Security and operations

- Static role tokens are a starter security adapter, not an organization identity provider.
- The process-local rate limiter must be shared for multi-worker deployment.
- Browser credential entry stores session tokens in memory only.
- WebSocket subprotocol credentials must be short-lived in a production identity design.

## Browser

- Automated route verification previously loaded the frontend; the final session observed authenticated API population and WebSocket reconnecting behavior.
- No systematic 320, 375, 768, 1024, 1440 viewport matrix was completed.
- WebGL support is browser/device dependent.
