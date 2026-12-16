# Traceon

Traceon adalah aplikasi desktop untuk mengimpor, memfilter, dan mengeksplorasi event log XES serta menemukan dan mengevaluasi model proses dengan PM4Py.

## Menjalankan aplikasi

Gunakan Python 3.11 atau lebih baru. Dari folder proyek di Windows:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m traceon
```

Gunakan **Open XES File** untuk membuka `.xes` atau `.xes.gz`, atau tentukan file ketika menjalankan aplikasi:

```powershell
.\.venv\Scripts\python.exe -m traceon --xes "path/ke/event_log.xes"
```

**Log Overview** menampilkan validasi impor, aktivitas, dan durasi case. **Case Explorer** menampilkan urutan event dan mendukung sorotan aktivitas. Halaman Activity & Endpoint Filter, Rework & Resource Filter, Sequence & Follower Filter, dan Duration & Activity Prevalence tetap tersedia untuk analisis lanjutan.

## Memfilter event log

Pilih **Event Log Filtering**, tentukan **Source log** dan aturan **Filter**, lalu klik **Apply Filter**. Panel hasil menunjukkan jumlah case, event, aktivitas unik, dan varian. Tab **Events**, **Variants**, dan **Evidence** menyediakan data pendukung. Pilih satu baris event atau evidence yang memuat case ID, lalu klik **Inspect Case** untuk melihat trace hasil filter.

**Activity name** dapat memakai checkbox untuk memilih beberapa aktivitas atau memilih mode **Exact Match**, **Starts With**, **Ends With**, **Contains**, dan **RegEx**. Pencocokan teks peka terhadap huruf besar dan kecil. Untuk pencocokan tanpa membedakan kapitalisasi, gunakan RegEx dengan awalan `(?i)`.

**Export XES** menyimpan seluruh hasil yang diterapkan. Ekspor filter Activity name tersedia sebagai **Saved sublog** selama log sumbernya aktif. Filter **First and last activity** memilih sublog tersebut ketika tersedia. File sumber dilindungi dari penimpaan. Filter tanggal membaca zona waktu asli dari XES sumber, sedangkan tabel event dan timestamp yang diekspor melalui PM4Py menggunakan UTC.

Pada peringkat varian, varian dengan frekuensi sama diurutkan berdasarkan urutan label aktivitas. Persentase pada hasil memakai jumlah case yang terpilih. **Export CSV** pada tabel mendukung seluruh baris atau hanya baris yang terlihat setelah pencarian, dengan opsi nilai persis dan perlindungan untuk spreadsheet.

## Discovery dan evaluasi

1. Buka event log yang akan dipakai sebagai input discovery dan evaluasi. Pilih **Process Discovery & DFG** lalu **Full Log Baseline** untuk memakai seluruh lifecycle dan varian dengan parameter standar miner.
2. Jalankan **Alpha Miner**, **Heuristics Miner (Petri Net)**, dan **Inductive Miner (Petri Net)**. Kartu menunjukkan jumlah place, transisi berlabel, transisi senyap, dan arc. Penanda **I** dan **F** menunjukkan token awal dan akhir. Gunakan **Find** untuk menyorot beberapa aktivitas, dengan memisahkan nama memakai koma.
3. Klik **Evaluate Model** pada tiap model. Evaluasi memakai Petri net yang sedang ditampilkan dan input discovery yang sama. Panel melaporkan hasil, termasuk alasan jika metrik tidak tersedia.
4. Buka **Compare Models** untuk struktur dan lima metrik. Panel menyimpan hasil ketiga miner untuk sumber, lifecycle, dan batas varian yang sama. Gunakan **Export Comparison CSV** untuk mengekspor tabel kualitas model.

Fitness dan precision memakai token-based replay, generalization memakai `generalization_tbr`, dan simplicity memakai ukuran bawaan Petri net PM4Py. Soundness memiliki batas 60 detik. Empat metrik lain tetap dihitung jika pemeriksaan soundness mencapai batas tersebut.

## Pengaturan demo BPI Challenge 2012

Buka log asli untuk soal A.1–A.4, A.6, dan A.7. Gunakan **Measure cases containing** untuk menghitung jumlah dan persentase case yang memuat aktivitas tertentu dalam hasil.

| Soal | Pengaturan di Event Log Filtering |
| --- | --- |
| A.1 | **Activity name → Starts With → `A_`**. Ukur `A_CANCELLED`. Ekspor sebagai `BPIC2012_A.xes`. |
| A.2 | **Lifecycle → `COMPLETE`**. Lihat daftar aktivitas yang hilang di **Evidence**. |
| A.3 | **Case attribute range → `case:AMOUNT_REQ` → `10000` sampai `20000`**. Ukur `A_APPROVED`. |
| A.4 | **Case contains activity → `A_APPROVED`** dan set **Check cases missing** ke `O_ACCEPTED`. Buka **Evidence** untuk menampilkan case ID. |
| A.5 | Pilih **Saved sublog** untuk `BPIC2012_A.xes`. Gunakan **First and last activity → `A_SUBMITTED` dan `A_DECLINED`**. Ukur `A_PREACCEPTED`. Gunakan nama baru jika mengekspor hasil. |
| A.6 | **Case start month → `2011-11`**. **Evidence** memuat case yang mempunyai event setelah bulan tersebut. |
| A.7 | **Most frequent variants → `5`**. Lihat urutan varian di **Variants** dan ukur `A_DECLINED`. |

Untuk B dan C, buka ulang `BPIC2012_A.xes` sebagai log aktif dan ikuti langkah discovery serta evaluasi di atas. Cari `A_APPROVED, A_REGISTERED, A_ACTIVATED` untuk menyorot bagian yang perlu diperbandingkan.

## Pengujian

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests_app -v
```

Gunakan `tests_app/synthetic_edge_cases.xes` untuk mencoba alur impor, filter, discovery, dan evaluasi tanpa dataset eksternal.
