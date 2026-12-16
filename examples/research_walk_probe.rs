//! Fork-only probe of ignore's serial and one-worker parallel walkers.
use ignore::{WalkBuilder, WalkState};
use std::collections::BTreeSet;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::{Duration, Instant};

fn builder(root: &Path) -> WalkBuilder {
    let mut b = WalkBuilder::new(root);
    b.hidden(false)
        .ignore(false)
        .parents(false)
        .git_ignore(false)
        .git_global(false)
        .git_exclude(false)
        .threads(1);
    b
}

fn parity(root: &Path) -> usize {
    let serial: BTreeSet<PathBuf> = builder(root)
        .build()
        .map(|entry| entry.expect("serial traversal"))
        .filter(|entry| entry.file_type().is_some_and(|t| t.is_file()))
        .map(|entry| entry.into_path())
        .collect();
    let paths = Mutex::new(Vec::new());
    builder(root).build_parallel().run(|| {
        let paths = &paths;
        Box::new(move |entry| {
            let entry = entry.expect("parallel traversal");
            if entry.file_type().is_some_and(|t| t.is_file()) {
                paths.lock().unwrap().push(entry.into_path());
            }
            WalkState::Continue
        })
    });
    let paths = paths.into_inner().unwrap();
    assert_eq!(paths.len(), serial.len());
    assert_eq!(paths.into_iter().collect::<BTreeSet<_>>(), serial);
    serial.len()
}

fn measure(root: &Path, parallel: bool, expected: usize) -> Duration {
    let count = AtomicUsize::new(0);
    let start = Instant::now();
    if parallel {
        builder(root).build_parallel().run(|| {
            let count = &count;
            Box::new(move |entry| {
                let entry = entry.expect("parallel traversal");
                if entry.file_type().is_some_and(|t| t.is_file()) {
                    count.fetch_add(1, Ordering::Relaxed);
                }
                WalkState::Continue
            })
        });
    } else {
        for entry in builder(root).build() {
            let entry = entry.expect("serial traversal");
            if entry.file_type().is_some_and(|t| t.is_file()) {
                count.fetch_add(1, Ordering::Relaxed);
            }
        }
    }
    let elapsed = start.elapsed();
    assert_eq!(count.load(Ordering::Relaxed), expected);
    elapsed
}

fn main() {
    let root = std::env::args_os().nth(1).expect("fixture root");
    let root = Path::new(&root);
    let expected = parity(root);
    assert!(expected > 0);
    println!("Exact file-set parity: {expected} files");
    for _ in 0..3 {
        measure(root, false, expected);
        measure(root, true, expected);
    }
    let mut serial = Vec::new();
    let mut parallel = Vec::new();
    for i in 0..16 {
        let order = if i % 2 == 0 { [false, true] } else { [true, false] };
        for mode in order {
            let ms = measure(root, mode, expected).as_secs_f64() * 1000.0;
            if mode {
                parallel.push(ms);
            } else {
                serial.push(ms);
            }
        }
    }
    println!("serial_ms={serial:?}");
    println!("parallel_one_worker_ms={parallel:?}");
    serial.sort_by(f64::total_cmp);
    parallel.sort_by(f64::total_cmp);
    let median = |v: &[f64]| (v[7] + v[8]) / 2.0;
    println!("serial_median_ms={:.6}", median(&serial));
    println!("parallel_median_ms={:.6}", median(&parallel));
}
