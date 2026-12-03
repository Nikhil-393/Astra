# NASA SMAP/MSL Local Data

This directory contains locally downloaded benchmark data for NASA SMAP/MSL anomaly detection research. Raw data is not redistributed or committed.

Expected source: https://github.com/khundman/telemanom

Requirements:

- `labeled_anomalies.csv`
- Original `train/*.npy` and `test/*.npy` arrays
- No manually invented units or timestamps

The loader preserves channel IDs and dataset metadata. It does not map anonymized channels to ASTRA-X subsystems or connect benchmark anomalies to FDIR/recovery.
