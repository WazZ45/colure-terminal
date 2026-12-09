//! Catalyst Terminal — Quantitative Pricing & Event-Study Engine (Rust)
//!
//! Zero external crate dependencies: pure Rust standard library implementation
//! compiled to a native C-ABI shared library (`cdylib`) for direct `ctypes`
//! integration with the Python FastAPI backend.

pub mod black_scholes;
pub mod event_study;
pub mod ffi;
