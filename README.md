# Traceon — Process Intelligence Studio (`bpic17_app`)

Aplikasi desktop berbasis **Python**, **PM4Py**, **pandas**, **Matplotlib**, dan **PySide6** untuk membaca, memvalidasi, memfilter, dan mengeksplorasi event log XES (khususnya **BPI Challenge 2017 / BPIC17**) secara interaktif tanpa angka hard-coded.

---

## 1. Struktur Folder

```text
tugas-kelompok-pm4py/
├── bpic17_app/
│   ├── __init__.py               # Metadata versi paket
│   ├── __main__.py               # Entrypoint aplikasi (`python -m bpic17_app`)
│   ├── analyzer.py               # Mesin analisis PM4Py & pandas (impor, filter, durasi, ringkasan)
│   ├── discovery.py              # Process Discovery PM4Py (DFG, Alpha, Heuristics, Inductive) & Sugiyama layout
│   ├── exporting.py              # Penulisan CSV dan metadata pendamping
│   ├── graph_view.py             # Kanvas vector interaktif PySide6 (zoom, pan, drag node, Bezier edges)
│   └── gui.py                    # Antarmuka desktop PySide6, QThread worker, & grafik Matplotlib
├── tests_app/
│   ├── test_analyzer.py          # Unit test log sintetis untuk skenario edge cases & verifikasi GUI
│   └── synthetic_edge_cases.xes  # File XES sintetis (10 case) siap dibuka di GUI saat demonstrasi
├── requirements.txt              # Daftar dependency untuk reproduksi environment
└── README.md                     # Dokumentasi instalasi, penggunaan, dan pemetaan soal ke menu
```

---

## 2. Langkah Instalasi di Komputer Lain

**Prasyarat Python** `>= 3.11`.

**Lingkungan uji integrasi** Windows 11 (build 26200), Python `3.13.7`, PM4Py `2.7.23.13`, PySide6 `6.12.0`, pandas `3.1.1`, NumPy `2.5.5`, dan Matplotlib `3.11.2`. Versi ini mencatat kombinasi yang diuji dengan log sintetis, termasuk `.xes` dan `.xes.gz`.

1. **Clone / ekstrak source code** lalu masuk ke direktori proyek:
   ```powershell
   cd tugas-kelompok-pm4py
   ```
2. **Buat dan aktifkan virtual environment:**
   - **Windows (PowerShell):**
     ```powershell
     python -m venv .venv
     .\.venv\Scripts\Activate.ps1
     ```
   - **macOS / Linux:**
     ```bash
     python3 -m venv .venv
     source .venv/bin/activate
     ```
3. **Instal paket yang diperlukan dari `requirements.txt`.**
   ```powershell
   pip install -r requirements.txt
   ```

### Pembaca XES

Aplikasi memakai `pm4py.read_xes` dengan pilihan pembaca bawaan PM4Py. Pada versi yang diuji, PM4Py memilih `r4pm` jika tersedia, lalu `rustxes` sebagai alternatif. Tanpa keduanya, PM4Py memakai pembaca bawaannya. Uji `.xes` dan `.xes.gz` menggunakan `iterparse` melalui `lxml`.

`r4pm`, Polars, dan PyArrow bersifat opsional untuk instalasi dasar. Jika memakai `r4pm`, pasang dukungan Polars dan PyArrow agar PM4Py dapat mengonversi hasil impor ke pandas. Kombinasi opsional ini belum diuji dalam uji integrasi tersebut. [Dokumentasi Rust4PM](https://rust4pm.aarkue.eu/docs/how-to/use-with-pm4py/) · [Konversi Polars ke pandas](https://docs.pola.rs/py-polars/html/reference/dataframe/api/polars.DataFrame.to_pandas.html)

```powershell
python -m pip install "r4pm[polars]" pyarrow
```

---

## 3. Petunjuk Penggunaan

### Menjalankan Aplikasi Desktop
Pastikan virtual environment aktif, lalu jalankan:
```powershell
python -m bpic17_app
```
Untuk memuat file `.xes` atau `.xes.gz` saat aplikasi dibuka, gunakan `--xes`.
```powershell
python -m bpic17_app --xes "path/ke/BPI Challenge 2017.xes"
```

Jika argumen `--xes` berisi path yang hilang atau menunjuk ke folder, terminal menampilkan pesan kesalahan dan aplikasi keluar dengan kode `2`. Tanpa `--xes`, aplikasi memuat `ignore_TUGAS-PM4PY/BPI Challenge 2017.xes` jika file tersebut tersedia, atau membuka jendela untuk memilih log.

### Alur Kerja di Aplikasi

Klik **Open XES File...** atau pilih **File → Open XES Event Log...** untuk membuka log. Sidebar mengelompokkan tujuh halaman ke dalam **Workspace**, **Process Analysis**, dan **Process Discovery**. Gunakan tombol di bagian atas sidebar untuk beralih ke tampilan ikon. Tombol tema di bagian bawah beralih antara mode gelap dan terang. Tema, keadaan sidebar, geometri jendela, dan ukuran panel serta kolom yang diatur pengguna disimpan untuk sesi berikutnya.

| Halaman | Fungsi |
| --- | --- |
| **Log Overview** | Periksa kualitas impor, jumlah case dan event, durasi, serta atribut log. |
| **Activity & Endpoint Filter** | Pilih aktivitas atau aturan awal/akhir trace. Gunakan **Pin to Comparison** untuk membandingkan hasil dengan preset. |
| **Rework & Resource Filter** | Cari aktivitas berulang pada tingkat case atau oleh resource yang sama. Periksa tabel event bukti. |
| **Sequence & Follower Filter** | Cari hubungan langsung atau tidak langsung dan periksa pasangan event saksi. |
| **Duration & Activity Prevalence** | Terapkan batas durasi, lalu periksa histogram dan prevalensi aktivitas pada kelompok fast dan slow. |
| **Case Explorer** | Cari ID case atau pilih **Inspect Case in Explorer** dari hasil yang menyediakan aksi itu. Periksa trace kronologis dan sorotan event. |
| **Process Discovery & DFG** | Pilih algoritma dan parameter, jalankan discovery, lalu periksa grafik dan tabel relasi di **Model Inspector**. Tutup inspector untuk memperluas grafik. Gunakan **Fit View** untuk melihat seluruh model atau **1:1** untuk kembali ke ukuran aktual. |

**Reload File** membaca ulang log, menghitung hasil dengan pengaturan terakhir yang diterapkan, dan memulihkan kontrol serta pencarian. Tabel perbandingan dimulai dari preset log yang diperbarui. **Reset Filters** mengembalikan kontrol, pencarian, dan tabel perbandingan ke nilai awal dengan log yang sudah dimuat. **About** menampilkan versi Python dan pustaka utama.

Impor dan analisis awal, perhitungan filter yang belum tersedia, discovery, serta penulisan ekspor berjalan di `QThread`. Discovery awal dimulai saat tab discovery pertama kali digunakan. Penerapan hasil ke widget dan model Qt, pembaruan grafik, dan rasterisasi PNG berjalan di thread GUI. Pembangunan scene untuk model besar dilakukan bertahap.

### Validasi Data dan Interpretasi Hasil

- **Impor XES.** Event tanpa case ID dibuang. Jika case ID diketahui dan ada aktivitas kosong atau timestamp tidak valid, seluruh case dikeluarkan agar durasi dan urutannya tidak dihitung dari trace yang terpotong. **Log Overview** melaporkan jumlah event dan case yang dikeluarkan serta menampilkan hingga lima ID case terdampak. Timestamp dikonversi ke UTC, dan timestamp tanpa zona diasumsikan UTC. Untuk timestamp yang sama dalam satu case, urutan dari hasil impor dipertahankan. Event berulang tetap dihitung.
- **Lifecycle dan urutan.** Pilihan lifecycle tertentu menghasilkan nol kecocokan ketika atributnya tidak tersedia atau nilainya tidak ditemukan. Pilih **All** untuk mencakup seluruh event. **Directly Followed By** mencari event yang bersebelahan setelah filter lifecycle. Kolom `first_step`, `second_step`, dan `events_between` mengacu pada trace utuh di **Case Explorer**, sedangkan kolom jumlah aktivitas menghitung event dalam lifecycle terpilih.
- **Resource.** **Any Resource** tetap menghitung kemunculan event tanpa resource yang diketahui. Opsi pengecualian hanya berlaku untuk **Same Resource**. Saat opsi dimatikan, kelompok dengan ID kosong atau tidak dikenal dapat muncul sebagai kelompok tersendiri.
- **Grafik.** **Duration & Activity Prevalence** membandingkan persentase case yang mengandung aktivitas pada kelompok fast dan slow. **DFG (Elapsed Gaps)** menampilkan rata-rata selang antara timestamp event sumber dan timestamp event berikutnya. Jika tersedia, DFG memakai `start_timestamp` untuk urutan dan untuk waktu mulai event berikutnya. Selang ini berbeda dari durasi pengerjaan satu aktivitas. Tabel **Inductive Miner (Process Tree)** menyertakan `child_order` agar urutan anak dapat diperiksa.

### Pilihan Ekspor

- **Export CSV** memakai **Visible rows – Exact CSV** secara default. Visible rows berarti baris yang lolos pencarian tabel. **All rows** menyertakan baris yang tersembunyi oleh pencarian. Kedua pilihan mengikuti urutan sortir tabel.
- **Exact CSV** mempertahankan nilai teks untuk alat analisis. **Spreadsheet-protected CSV** menambahkan awalan literal `Text: ` pada teks yang menyerupai formula, termasuk judul kolom jika perlu. Nilai numerik tetap. Gunakan Exact CSV saat nilai teks asli dibutuhkan.
- Ekspor CSV dari GUI menyertakan file pendamping `<nama-file>.csv.pm4py.json` jika nama file berakhiran `.csv`. File ini mencatat log sumber, cakupan, pengaturan yang diterapkan, dan hash SHA-256 CSV. **Export Summary (CSV)** memuat preset latihan dan hasil pemisahan durasi yang terakhir diterapkan. PNG menyimpan metadata model yang tampil dan memakai algoritma model tersebut untuk nama file awal.

### Latihan BPIC17 dan evaluasi model Sepsis

1. Buka BPIC17 lewat **Open XES File**. **Log Overview** menandai **11.7 A** (jumlah kasus) dan **11.7 B** (rata-rata durasi). Pilih **BPIC17 Exercise** di **Activity & Endpoint Filter** untuk **11.7 C–E**, di **Rework & Resource Filter** untuk **11.15–11.18**, atau di **Sequence & Follower Filter** untuk **11.22**. Preset menerapkan filter yang sama dengan kontrol manual. Pilih baris hasil dan gunakan **Inspect Case** untuk memeriksa bukti.
2. Untuk Tahap 2, buka Sepsis Cases dan buka **Process Discovery & DFG**. Pilih **Alpha Miner**, klik **Full Log Baseline**, lalu **Discover**. Baseline memakai semua lifecycle dan varian. Ulangi dengan **Inductive Miner (Petri Net)**. Tombol baseline juga mengatur noise Inductive ke `0.0`. Pada Petri net, **I** menandai jumlah token awal dan **F** jumlah token akhir. Keduanya dapat muncul pada satu place dan ikut diekspor ke PNG.
3. Setelah model tampil, klik **Evaluate Model**. Panel menampilkan hasil dari Petri net dan input discovery yang sama. Gunakan **Evaluation Results** untuk membuka atau menutup panel, serta **Export Evaluation CSV** untuk menyimpan hasil dan metadata. DFG dan Process Tree tetap tidak mendukung evaluasi Petri net, namun **Heuristics Miner kini menghasilkan Petri net yang dapat dievaluasi** (melalui konversi Heuristics Net ke Petri Net PM4Py). Panel akan menampilkan hasil lima metrik: Soundness, Fitness, Precision, Generalization, dan Simplicity.

| Metrik | Makna dan fungsi PM4Py |
| --- | --- |
| Soundness | Kemampuan model menyelesaikan alur secara sah. `check_soundness` menghasilkan **Sound** atau **Not Sound** dan informasi diagnostik yang tersedia. |
| Fitness | Seberapa baik log dapat diputar ulang pada model. Nilai dari `fitness_token_based_replay` adalah `log_fitness`. |
| Precision | Seberapa jauh model membatasi perilaku tambahan. Menggunakan `precision_token_based_replay`. |
| Generalization | Kemampuan model mengakomodasi perilaku serupa di luar sampel. Menggunakan `generalization_tbr`. |
| Simplicity | Kesederhanaan struktur Petri net menurut ukuran bawaan `simplicity_petri_net`. |

Setiap metrik memakai pengaturan bawaan PM4Py. Kegagalan dilaporkan sebagai **N/A** dengan alasan. Soundness dijalankan di proses terpisah dengan batas 60 detik karena graf keterjangkauan dapat tumbuh besar. Saat batas tercapai, empat metrik kualitas tetap dihitung. *Discovery time* mengukur pemanggilan miner saja, sedangkan *evaluation time* mengukur kelima pemeriksaan, termasuk waktu yang digunakan proses soundness. Impor, praproses sebelum pemanggilan miner, render, dan penulisan ekspor berada di luar pengukuran tersebut. Nama dataset, jumlah kasus/event/aktivitas, parameter, dan versi PM4Py tercatat di panel dan CSV evaluasi.

Lihat [catatan revisi dan validasi proyek](PROJECT_VALIDATION.md) untuk pemetaan F01–F12 dan bukti pengujian.

### Menjalankan Pengujian Unit & Demo Log Sintetis (Edge Cases)
1. **Pengujian otomatis via terminal:**
   ```powershell
   python -m unittest discover -s tests_app -v
   ```
2. **Demonstrasi interaktif di GUI:** Klik **Open XES File...** lalu pilih `tests_app/synthetic_edge_cases.xes` (10 case buatan dengan total rata-rata durasi tepat `10.00` hari) untuk membuktikan seluruh 8 skenario *edge case*:
   - `CASE_01_DUP_ACCEPTED`: `O_Accepted` 2× → dihitung 1× di filter `Contains O_Accepted` (durasi tetap 10 hari penuh).
   - `CASE_02_MID_CANCELLED` vs `CASE_03_END_CANCELLED`: hanya yang berakhir `O_Cancelled` yang lolos filter `Ends With O_Cancelled` (2 case total bersama `CASE_10`).
   - `CASE_04_BOTH_ACCEPT_REFUSE`: lolos kedua filter `Contains O_Accepted` (4 case) dan `Contains O_Refused` (1 case).
   - `CASE_05_FRAUD_SCHED2_COMP1`: `schedule` 2× tapi `complete` 1× → **tidak** lolos `Rework (complete ≥ 2)`.
   - `CASE_06_FRAUD_DIFF_RES`, `CASE_07_FRAUD_SAME_RES`, `CASE_08_FRAUD_EMPTY_RES`: ketiganya lolos `Any Resource` (3 case), namun pada `Same Resource` hanya `CASE_07_FRAUD_SAME_RES` (`User_X`) yang lolos (1 case).
   - `CASE_09_CANCEL_THEN_ACCEPT` vs `CASE_10_ACCEPT_THEN_CANCEL`: pada `Sequence (O_Cancelled → O_Accepted)`, hanya `CASE_09` yang lolos (`1 / 10 = 10.00%`), sekaligus menjadi 1-satunya *Slow Case* (`50.0` hari ≥ 45 hari).

---

## 4. Pemetaan Soal Bab 11 (`BPIC-2017.pdf`) ke Navigasi Menu Aplikasi

Antarmuka aplikasi disusun berdasarkan fungsi analitik Process Mining yang umum agar pengguna dapat mengeksplorasi log secara bebas. Berikut pemetaan tiap soal wajib (dan fitur tambahan) ke tab menu serta pengaturan filter yang dipilih:

Angka BPIC17 pada tabel berasal dari dokumentasi proyek sebelumnya. Uji integrasi fase akhir memakai log sintetis dan belum memverifikasi angka tersebut atau mencocokkan pemetaan dengan PDF soal.

| Soal / Kebutuhan | Menu Tab di Aplikasi | Navigasi & Pengaturan Filter | Output & Bukti yang Ditampilkan |
| :--- | :--- | :--- | :--- |
| **Impor & Validasi XES** | **Top Bar** & **`Log Overview`** | Klik **Open XES File...** → pilih `BPI Challenge 2017.xes` | Nama file, status validasi, jumlah case & event, daftar atribut XES, nilai `lifecycle:transition`, & ketersediaan `org:resource`. |
| **Exercise 11.7 A** *(Jumlah keseluruhan case)* | **`Log Overview`** | Langsung tampil di kartu KPI **TOTAL CASES** (atau baris `All Cases` di tab berikutnya) | `31,509` unique cases. |
| **Exercise 11.7 B** *(Rata-rata cycle time seluruh case)* | **`Log Overview`** | Langsung tampil di kartu KPI **MEAN CYCLE TIME** & tabel **All Cases & Cycle Time Duration** | `21.9 days` (`21.8996 days`) dihitung dari `max - min` timestamp trace utuh. |
| **Exercise 11.7 C** *(Successful cases & mean cycle time — contains `O_Accepted`)* | **`Activity & Endpoint Filter`** | • **Filter Rule:** `Contains Activity (≥ 1 in trace)`<br>• **Activity:** `O_Accepted`<br>• **Lifecycle:** `All` → klik **Apply Filter** *(opsional: klik **Pin to Comparison**)* | Jumlah case (`17,228`), persentase (`54.68%`), mean cycle time trace utuh (`18.1 days`), daftar case ID, & tombol **Inspect Case in Explorer**. |
| **Exercise 11.7 D** *(Unsuccessful cases & mean cycle time — contains `O_Refused`)* | **`Activity & Endpoint Filter`** | • **Filter Rule:** `Contains Activity (≥ 1 in trace)`<br>• **Activity:** `O_Refused`<br>• **Lifecycle:** `All` → klik **Apply Filter** | Jumlah case (`3,720`), persentase (`11.81%`), mean cycle time trace utuh (`16.9 days`), daftar case ID (tidak dipaksa saling eksklusif dengan 11.7 C). |
| **Exercise 11.7 E** *(Canceled cases & mean cycle time — event terakhir `O_Cancelled`)* | **`Activity & Endpoint Filter`** | • **Filter Rule:** `Ends With Activity (Last event in trace)`<br>• **Activity:** `O_Cancelled`<br>• **Lifecycle:** `All` → klik **Apply Filter** | Jumlah case (`4,436`), persentase (`14.08%`), mean cycle time (`23.5 days`), daftar case yang benar-benar berakhir di `O_Cancelled`. |
| **Exercise 11.15** *(`W_Assess Potential Fraud` selesai `complete` minimal 2×)* | **`Rework & Resource Filter`** | • **Activity:** `W_Assess potential fraud`<br>• **Lifecycle:** `complete`<br>• **Min Occurrences (≥):** `2`<br>• **Resource Scope:** `Any Resource (Case-Level Rework)` → klik **Apply Filter** | Jumlah case (`13 cases` / `0.0413%`), jumlah event bukti (`27 events`), tabel case terpilih, & tabel **Supporting Event Evidence** berstatus `complete`. |
| **Exercise 11.18** *(`W_Assess Potential Fraud` selesai `complete` minimal 2× oleh resource sama)* | **`Rework & Resource Filter`** | • Pengaturan sama seperti 11.15<br>• Ubah **Resource Scope:** `Same Resource (Identical Resource in Case)`<br>• Centang **Exclude Empty / UNKNOWN Resource** → klik **Apply Filter** | Jumlah case (`3 cases`), Resource ID identik (`User_144`, `User_143`), jumlah penyelesaian per resource, timestamp bukti, & tombol **Inspect Case in Explorer**. |
| **Exercise 11.22** *(`O_Cancelled` diikuti `O_Accepted` kemudian dalam trace & persentasenya)* | **`Sequence & Follower Filter`** | • **First Activity (A):** `O_Cancelled`<br>• **Relation:** `Eventually Followed By (A ... → B, i < j)`<br>• **Second Activity (B):** `O_Accepted`<br>• **Lifecycle:** `All` → klik **Apply Sequence Filter** | Jawaban `Yes`, numerator (`902 cases`), denominator (`31,509 cases`), persentase (`2.86%`), & tabel pasangan event saksi (*witness pairs* + `events_between`). |
| **Fitur Tambahan — Example 11.10** *(Fast `< 45d` vs Slow `≥ 45d` & Histogram)* | **`Duration & Activity Prevalence`** | • Atur **Slow Case Threshold (days):** `45.0` → klik **Apply Split** | Perbandingan jumlah & persentase Fast (`30,198`) vs Slow (`1,311`), histogram distribusi durasi, persentase case per aktivitas, & daftar *Slow Cases*. |
| **Case Explorer & Ekspor CSV** | **`Case Explorer`** & tombol **Export CSV** di tiap tab | Cari Case ID di panel kiri atau klik **Inspect Case in Explorer** dari tab mana saja; pilih **Highlight Activity** di kanan atas | Urutan kronologis event (`step`, `timestamp`, `activity`, `lifecycle`, `resource`, `OfferID`) dengan *highlight* warna & ekspor CSV. |

---

## 5. Sumber Dataset

Dataset **BPI Challenge 2017 (`BPI Challenge 2017.xes`)** tidak disertakan dalam repositori ini karena ukurannya (~552 MB). Dataset asli dapat diunduh dari sumber resmi:

- **4TU.ResearchData — BPI Challenge 2017:** https://data.4tu.nl/articles/dataset/BPI_Challenge_2017/12696884 (`doi:10.4121/uuid:5f3067df-f10b-45da-b98b-86ae4c7a310b`)
