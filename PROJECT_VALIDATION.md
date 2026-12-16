# Traceon — Validasi Tahap 1 dan Tahap 2

## Catatan revisi Tahap 1

| Temuan | Perubahan | Bukti yang diperiksa |
| --- | --- | --- |
| Nomor latihan sulit ditemukan dari antarmuka. | 11.7 A dan B ditandai di Log Overview. Enam latihan filter mempunyai preset bernomor di halaman masing-masing. | Pengujian preset memeriksa aturan yang benar-benar diterapkan dan akses ke bukti kasus. |
| Hasil perlu dapat ditelusuri sampai kasus dan event. | Preset memakai filter dan tabel bukti yang sudah ada, termasuk pasangan saksi untuk 11.22. | Regresi sintetis mencakup event duplikat, endpoint, siklus hidup, resource, dan urutan event. |
| Dataset selain BPIC17 dapat tidak memiliki aktivitas, lifecycle, atau resource yang diperlukan preset. | Pemilihan preset memperlihatkan pesan yang sesuai jika prasyarat tidak tersedia. Filter umum tetap memakai atribut dari log aktif. | Pemeriksaan implementasi dan pengujian dataset terpisah. |

Catatan ini merangkum temuan audit aplikasi. Masukan diskusi kelas belum tersedia untuk dicocokkan satu per satu.

## Bukti kepatuhan

| Kode | Implementasi | Status verifikasi |
| --- | --- | --- |
| F01 | Impor XES/XES.GZ, pemeriksaan atribut wajib, dan pelaporan kesalahan. | Terverifikasi pada BPIC17 penuh, Sepsis, dan fixture yang mengandung data tidak valid. |
| F02 | Ringkasan log, frekuensi aktivitas, cakupan kasus, dan durasi berdasarkan trace penuh. | Terverifikasi pada data asli dan fixture. |
| F03 | Ringkasan 11.7 A–B dan preset *contains* serta *ends with* untuk C–E. | Terverifikasi pada BPIC17 penuh lewat GUI. |
| F04 | Preset 11.15 untuk minimal dua event `complete` per kasus dan tabel bukti. | Terverifikasi pada BPIC17 penuh lewat GUI. |
| F05 | Preset 11.18 untuk minimal dua event `complete` oleh resource teridentifikasi yang sama. | Terverifikasi pada BPIC17 penuh lewat GUI. |
| F06 | Preset 11.22 dengan saksi *eventually follows* dan denominator seluruh kasus aktif. | Terverifikasi pada BPIC17 penuh lewat GUI. |
| F07 | Case Explorer, pencarian, Reset Filters, serta ekspor ringkasan dan bukti CSV. | Terverifikasi pada suite regresi. |
| F08 | Ringkasan dataset Sepsis tersedia melalui alur impor yang sama. | Terverifikasi pada Sepsis resmi lewat GUI. |
| F09 | Alpha dan Inductive Miner Petri Net berjalan dari GUI. Baseline menggunakan semua lifecycle dan varian. | Terverifikasi pada Sepsis resmi lewat GUI. |
| F10 | Kanvas Petri net membedakan place, transition, silent transition, arc, token awal (**I**), dan token akhir (**F**). | Terverifikasi untuk struktur dan rendering offscreen. |
| F11 | Panel evaluasi memanggil pemeriksaan soundness PM4Py untuk net dan marking yang ditemukan. | Sebagian. Soundness Alpha diperoleh, coverability Inductive melewati batas komputasi. |
| F12 | Panel dan CSV evaluasi memuat fitness, precision, generalization, simplicity, status, diagnostik, dan waktu eksekusi. | Terverifikasi pada kedua model Sepsis. |

## Hasil aktual BPIC17

Tes akhir mengimpor file [BPI Challenge 2017, 4TU.ResearchData](https://data.4tu.nl/datasets/34c3f44b-3101-4ea9-8281-e38905c68b8d) lewat **Open XES File**, dengan `PM4PY_DEFAULT_XES_PARSER=iterparse`, Qt offscreen, dan tanpa pekerjaan pengujian lain yang berjalan bersamaan. Traceon menerima 31.509 kasus, 1.202.267 event, dan 26 aktivitas, dengan 0 event ditolak. Semua latihan berhasil dijalankan dari GUI. Parser melaporkan sekitar 34 detik untuk tahap membaca XML. Run awal melewati batas harness 440 dan 180 detik, sedangkan run diagnostik dengan proyeksi lima atribut menghasilkan delapan jawaban yang sama dengan impor penuh.

| Latihan | Parameter | Hasil terukur | Contoh case ID dari tabel |
| --- | --- | --- | --- |
| 11.7 A | Seluruh log | 31.509 kasus | Cakupan seluruh kasus |
| 11.7 B | Rata-rata selisih timestamp terakhir dan pertama tiap trace | 21,8996 hari | Cakupan seluruh kasus |
| 11.7 C | Memuat `O_Accepted`, seluruh lifecycle | 17.228 kasus (54,6764%), rata-rata 18,1343 hari | `Application_652823628` |
| 11.7 D | Memuat `O_Refused`, seluruh lifecycle | 3.720 kasus (11,8062%), rata-rata 16,8775 hari | `Application_1691306052` |
| 11.7 E | Event terakhir `O_Cancelled`, seluruh lifecycle | 4.436 kasus (14,0785%), rata-rata 23,5104 hari | `Application_1746793196` |
| 11.15 | Minimal dua `W_Assess potential fraud` berstatus `complete` per kasus | 13 kasus (0,0413%) dan 27 event bukti | `Application_1021748617` |
| 11.18 | Aktivitas, lifecycle, dan ambang yang sama, dengan resource teridentifikasi yang sama | 3 kasus (0,0095%) dan 6 event bukti | `Application_1221917431` |
| 11.22 | `O_Accepted` muncul setelah `O_Cancelled`, seluruh lifecycle | Ya, 902 kasus (2,8627%), satu pasangan saksi per kasus | `Application_428409768` |

Persentase menggunakan 31.509 kasus sebagai denominator. Durasi C–E memakai trace utuh. Hasil cocok dengan angka pembanding sebelumnya di README pada presisi yang dicantumkan. Materi jawaban dosen yang terpisah belum tersedia untuk konfirmasi independen.

## Baseline Sepsis Cases

[Sepsis Cases, 4TU.ResearchData](https://data.4tu.nl/datasets/33632f3c-5c48-40cf-8d8f-2db57f5a6ce7) dimuat melalui **Open XES File** dan diproses dengan PM4Py 2.7.23.13. Kedua miner memakai 1.050 kasus, 15.214 event, 16 aktivitas, seluruh lifecycle, dan seluruh varian. Noise Inductive diatur ke `0.0`. Pengujian membandingkan kesetaraan kedua DataFrame input discovery. Masing-masing model memiliki satu token awal dan satu token akhir, keduanya pada place terpisah.

| Pengukuran | Alpha Miner | Inductive Miner |
| --- | ---: | ---: |
| Place, transition, arc | 6, 16, 34 | 39, 50, 116 |
| Soundness | Not Sound | N/A |
| Fitness (`log_fitness`) | 0,265890 | 1,000000 |
| Precision | 0,442642 | 0,257621 |
| Generalization | 0,913179 | 0,902453 |
| Simplicity | 0,478261 | 0,622378 |
| Waktu discovery | 0,206 s | 1,004 s |
| Waktu evaluasi | 85,840 s | 231,286 s |

PM4Py melaporkan bahwa Alpha bukan *workflow net*. Pengecekan soundness Inductive mencapai batas 60 detik sehingga statusnya belum dapat ditentukan. Inductive memutar ulang log dengan fitness lebih tinggi dan precision lebih rendah. Nilai simplicity yang lebih tinggi mengikuti ukuran struktural PM4Py, walaupun Inductive menghasilkan lebih banyak elemen. Waktu adalah hasil pengukuran dua run verifikasi pada lingkungan ini. Kedua PNG dapat didekode dan kedua CSV berisi lima baris metrik dengan status dan jumlah kasus yang sesuai.

## Pengujian dan batasan

Suite regresi dijalankan dari root proyek dengan PowerShell dan Qt offscreen.

```powershell
$env:QT_QPA_PLATFORM='offscreen'
$env:MPLCONFIGDIR=Join-Path $env:TEMP 'traceon-validation-mpl'
$env:OPENBLAS_NUM_THREADS='1'
$env:OMP_NUM_THREADS='1'
.\.venv\Scripts\python.exe -u -B -m unittest discover -s tests_app -v
```

Hasil akhir suite adalah **73 lulus, 0 gagal, 0 dilewati** dalam 94,627 detik. Tes mencakup regresi filter dan ekspor, pergantian dataset, model Alpha dan Inductive kecil, net yang tidak sound, token awal/akhir ganda, kegagalan terisolasi per metrik, serta penghentian proses soundness saat batas waktu tercapai. Harness GUI Sepsis juga menguji DFG yang tidak mendukung evaluasi, pemblokiran evaluasi ganda, pergantian tema, ukuran jendela, dan sidebar selama evaluasi.

- Tes awal menunjukkan bahwa Alpha menambahkan kolom bantu pada DataFrame masukan. Discovery sekarang memberikan salinan struktural ke miner dan menyimpan proyeksi asli bersama model.
- Penelusuran ulang Sepsis menunjukkan PM4Py tertahan di graf keterjangkauan pada evaluasi Inductive. Pemeriksaan soundness sekarang memakai proses terpisah dengan batas 60 detik. Hasil lewat batas dilaporkan sebagai **N/A**, sementara empat metrik kualitas tetap dijalankan pada model asli. Proses soundness menerima net dan dua marking hasil discovery melalui serialisasi objek PM4Py. Tidak ada inferensi status soundness dari empat metrik kualitas.
- Pada run dengan beberapa pekerjaan berat bersamaan, tes respons proses soundness untuk net kecil ikut melewati batas. Run akhir memakai satu thread BLAS/OpenMP dan memberi waktu startup lebih panjang pada jalur keberhasilan di tes. Batas aplikasi tetap 60 detik.
- Heuristics Miner kini menghasilkan Petri net yang dapat dievaluasi panel Evaluation (5 metrik: Soundness, Fitness, Precision, Generalization, Simplicity) melalui konversi Heuristics Net ke Petri Net PM4Py. Grafik tetap menampilkan Heuristics Net/dependency matrix.
- PM4Py 2.7.23.13 memberi peringatan deprekasi pada `check_soundness`. Implementasi dan hasil di sini berlaku untuk versi yang diuji.

## Luaran pengumpulan

Dokumen soal dari dosen menjadi acuan konfigurasi. Materi jawaban terpisah, catatan kontribusi anggota, dan video untuk Kulon harus dilengkapi oleh kelompok. Verifikasi GUI otomatis menggunakan Qt offscreen. Tampilan Windows native dan penyerahan eksternal memerlukan pemeriksaan tersendiri.
