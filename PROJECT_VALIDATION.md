# Validasi Traceon

Jalankan `python -m unittest discover -s tests_app -v` dari virtual environment proyek. Pengujian memakai Qt offscreen dan fixture `tests_app/synthetic_edge_cases.xes`.

| Alur | Pemeriksaan |
| --- | --- |
| Impor | Atribut wajib, timestamp tidak valid, event dengan waktu sama, sumber XES terkompresi, dan validasi saat memuat ulang. |
| Filter | Filter event dan case, rentang inklusif, bulan mulai pada zona waktu asli, urutan varian, hasil kosong, dan ekspor XES. |
| Discovery | Petri net, marking, dan jumlah elemen dari Alpha, Heuristics, dan Inductive. Pemeriksaan relasi dan orientasi grafik juga mencakup DFG dan process tree. |
| Evaluasi | Konsistensi antara model visual dan model yang dievaluasi, metrik independen, diagnostik untuk model yang tidak sound, dan pemisahan hasil berdasarkan input discovery. |
| Ekspor | Snapshot data, dampak pencarian dan sortir, provenance CSV dan PNG, perlindungan file sumber, dan pemulihan saat ekspor gagal. |

Untuk uji demo UAS, jalankan langkah di [README.md](README.md) dari log asli hingga ekspor sublog, lalu muat ulang sublog dan evaluasi tiga Petri net. Cocokkan jumlah case dan event yang tampil sebelum membandingkan metrik.
