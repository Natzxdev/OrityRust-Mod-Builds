# Pasang mod store

1. GitHub: buat repo **publik** `Natzxdev/OrityRust-Mod-Builds` (kosong), lalu isi dengan file ini.
2. GitHub > Settings (akun) > Developer settings > Fine-grained tokens: token baru,
   hanya repo `OrityRust-Mod-Builds`, izin **Contents: Read and write** dan **Actions: Read and write**.
3. Cloudflare: dash.cloudflare.com > My Profile > API Tokens > Create Token > template
   **Edit Cloudflare Workers**, tambah izin **Account > D1 > Edit**, lalu buat.
4. Termux: `python scripts/pasang_cloudflare.py`, tempel kedua token saat diminta.
   Script membuat D1, memasang Worker, dan menulis alamatnya ke repo launcher.
5. Setiap APK baru (arm64 dari workflow android): jalankan **Actions > store-base** dengan
   commit 40 karakter dari APK itu. Tunggu hijau, baru Compile dari HP.

Batas bawaan: 5 build per alamat dan 30 build total per hari (atas `worker/src/index.js`).
