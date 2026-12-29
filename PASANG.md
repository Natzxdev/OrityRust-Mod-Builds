# Pasang mod store

1. GitHub: buat repo **publik** `Natzxdev/OrityRust-Mod-Builds` (kosong), lalu isi dengan file ini.
2. GitHub > Settings (akun) > Developer settings > Fine-grained tokens: token baru,
   hanya repo `OrityRust-Mod-Builds`, izin **Contents: Read and write** dan **Actions: Read and write**.
3. Cloudflare (dashboard, lewat browser HP):
   - Storage & Databases > D1 > Create database, nama `orityrust-store`. Tabel dibuat otomatis.
   - Workers & Pages > Create Worker, nama `orityrust-build` > Deploy > Edit code:
     ganti seluruh isi dengan `worker/src/index.js`, Deploy.
   - Worker > Settings > Bindings: tambah D1, nama variabel `DB`, database `orityrust-store`.
   - Settings > Variables and Secrets: variabel `REPO` = `Natzxdev/OrityRust-Mod-Builds`,
     **secret** `GITHUB_TOKEN` = token langkah 2.
4. Alamat Worker (`https://orityrust-build.<akun>.workers.dev`) tulis ke
   `OrityRust/packaging/android/build-server.txt` di repo launcher, commit, push.
5. Setiap APK baru (arm64 dari workflow android): jalankan **Actions > store-base** dengan
   commit 40 karakter dari APK itu. Tunggu hijau, baru Compile dari HP.

Batas bawaan: 5 build per alamat dan 30 build total per hari (atas `worker/src/index.js`).
