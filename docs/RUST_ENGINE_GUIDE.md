# Rust Quant Engine Rehberi (C'den Rust'a Hızlı Köprü)

Bu belge, `engine/` klasöründeki Rust çekirdeğinin nasıl çalıştığını ve C bilen biri için temel Rust kavramlarının bu projede nerede kullanıldığını özetler.

---

## 1. Klasör Yapısı

```text
engine/
├── Cargo.toml             # Proje yapılandırması (crate-type = ["cdylib", "rlib"])
└── src/
    ├── lib.rs             # Modül girişi
    ├── black_scholes.rs   # Black-Scholes fiyat, Greeks, Newton-Raphson IV Solver, Term-Structure
    ├── event_study.rs     # Olay istatistikleri (ortalama, medyan, up-rate, exceedance)
    └── ffi.rs             # Python'un `ctypes` ile çağırdığı C-ABI (`extern "C"`) köprüsü
```

## 2. C Bilen Biri İçin Bu Koddaki 5 Temel Rust Kavramı

1. **`Option<f64>` (NULL pointer yerine güvenli tip):**  
   C'de çözülemeyen bir IV için `-1.0` veya `NaN` gibi sihirli sayılar döndürülür ve unutulursa bug olur. Rust'ta `solve_implied_volatility(...) -> Option<f64>` döner: çözüm varsa `Some(0.42)`, arbitraj ihlali varsa `None`. Derleyici seni ikisini de ele almaya zorlar.
2. **`enum` + `match` (C `enum`'unun süper güçlü hali):**  
   `OptionType::Call` ve `OptionType::Put` üzerinden `match` yazınca bir dalı unutursan kod derlenmez.
3. **Varsayılan olarak `immutable` (değişmez) değişkenler:**  
   `let spot = 130.0;` değiştirilemez; değiştireceksen açıkça `let mut sigma = ...;` yazarsın.
4. **Slice `&[f64]` (Pointer + Uzunluk bir arada):**  
   C'deki `(const double *arr, size_t len)` ikilisi Rust'ta tek bir güvenli tip olarak `&[f64]` şeklinde geçer; sınır dışı bellek okuma (*buffer overflow*) derleme/çalışma zamanında engellenir.
5. **C-FFI (`#[no_mangle] pub extern "C"` + `unsafe`):**  
   `ffi.rs` dosyasında Python'dan ham pointer aldığımız tek yer `unsafe` bloğu içindedir; hemen `slice::from_raw_parts` ile güvenli Rust slice'ına çevirip tüm hesaplamayı %100 güvenli Rust fonksiyonlarına (`black_scholes.rs`, `event_study.rs`) devrederiz.

## 3. Nasıl Derlenir & Test Edilir?

```powershell
# Rust birim testlerini çalıştır
cd engine
cargo test

# Optimize edilmiş yerel paylaşım kütüphanesini derle (catalyst_engine.dll)
cargo build --release

# Kök klasörde Python vs Rust benchmark'ı çalıştır (50.000 opsiyon kontratı)
cd ..
.\.venv\Scripts\python.exe scripts\benchmark_rust.py --count 50000
```
