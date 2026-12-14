# 4_share: clinical table for the Lakeshore margin model

Builds `clinical_table_coded_1.csv` from the coded dataset on the group's
server: one row per participant (n = 318), with study code, age at
diagnosis (in years), nuclear grade, margin width in millimetres, receptor
status, radiotherapy (yes or no), and local recurrence with time to event in
months.

Direct identifiers are not in the table. The key from study code to medical
record number stays with the project lead on the hospital network.

Status: the table is built and sits in `append_only/dcis_margin_imaging/4_share/`
on the server. It has not been sent anywhere.

Next step: send the table to R. Lindqvist's group at Lakeshore.
