# ASTRA-X Viva Preparation

## Likely questions

- How is synthetic telemetry generated reproducibly?
- Why is complete-run splitting required?
- What does a false alarm represent?
- How does objective-based recovery verification differ from variance checks?
- Why can a stable-but-unhealthy state not be VERIFIED?
- How does the deterministic FDIR engine differ from the ML recommendation layer?
- What does an active model mean?
- Why were no final-experiment models activated?
- What do weak zero-F1 risk results demonstrate?
- How are missing telemetry and packet loss represented?
- Why is the project not flight-certified?
- What does LSTM add and why was it unavailable?

## Evidence to quote

- 63 dedicated campaign runs completed.
- Training used 103 completed runs and 56,800 windows.
- 61/21/21 chronological complete-run split.
- 16 final-experiment models registered.
- Communication Isolation Forest: F1 0.870.
- Power Isolation Forest: F1 1.000.
- Propulsion Isolation Forest: F1 0.928.
- Thermal Isolation Forest: F1 0.663.
- All held-out risk-model F1 values were 0.000.
- Communication live recovery remained FAILED at approximately 0.05 delivery.
