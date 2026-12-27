#![forbid(unsafe_code)]

use std::collections::{BTreeMap, HashSet};

const MOST_FILES: usize = 192;
const MOST_TOTAL_BYTES: usize = 16 << 20;
const MOST_FILE_BYTES: usize = 128 * 1024;
const MOST_ASSET_BYTES: usize = 4 << 20;
const MOST_NAME_BYTES: usize = 200;
const HEADER: &[u8] = b"bplist00";
const TRAILER_BYTES: usize = 32;
const DATA: u8 = 4;
const ASCII_STRING: u8 = 5;
const DICTIONARY: u8 = 13;
const ASSET_EXTENSIONS: [&str; 11] = ["png", "jpg", "jpeg", "usdz", "obj", "glb", "gltf", "wav", "caf", "m4a", "aac"];

pub const MOST_BYTES: usize = MOST_TOTAL_BYTES + (64 << 10);

pub fn allowed_path(path: &str) -> bool {
    let parts = path.split('/').count();
    let part_allowed = |part: &str| {
        !part.is_empty()
            && !part.starts_with('.')
            && !part.ends_with('.')
            && part.bytes().all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'.' | b'_'))
    };
    if !(1..=MOST_NAME_BYTES).contains(&path.len()) || parts > 4 || !path.split('/').all(part_allowed) {
        return false;
    }
    if path == "plugin.json" {
        true
    } else if path.starts_with("documents/") {
        path.ends_with(".loom") && !path.ends_with(".test.loom") && !path.ends_with(".mock.loom")
    } else if path.starts_with("l10n/") {
        path.ends_with(".json") && parts == 2
    } else if path.starts_with("tests/") {
        parts == 2 && (path.ends_with(".test.loom") || path.ends_with(".mock.json"))
    } else if let Some(name) = path.strip_prefix("assets/") {
        parts == 2
            && name
                .rsplit_once('.')
                .is_some_and(|(_, extension)| ASSET_EXTENSIONS.iter().any(|one| extension.eq_ignore_ascii_case(one)))
    } else {
        false
    }
}


use std::ops::Range;

const MAX_OBJECTS: usize = MOST_FILES * 2 + 1;
pub const MAX_TAIL: usize = TRAILER_BYTES + MAX_OBJECTS * 8;
const NAME_PREFIX: usize = 10 + MOST_NAME_BYTES;
const DICTIONARY_PREFIX: usize = 10 + MOST_FILES * 16;

pub struct Layout {
    spans: Vec<(usize, usize)>,
    root: usize,
    refs: usize,
}

impl Layout {
    pub fn spans(&self) -> &[(usize, usize)] { &self.spans }
    pub fn root(&self) -> usize { self.root }
    fn prefix_len(&self, index: usize) -> usize {
        self.spans[index].1.min(if index == self.root { DICTIONARY_PREFIX } else { NAME_PREFIX })
    }
}

pub fn layout(header: &[u8], tail: &[u8], length: usize) -> Option<Layout> {
    if !(HEADER.len() + TRAILER_BYTES + 1..=MOST_BYTES).contains(&length)
        || header != HEADER || tail.len() != MAX_TAIL.min(length) { return None; }
    let origin = length - tail.len();
    let trailer = tail.len().checked_sub(TRAILER_BYTES)?;
    let width = usize::from(*tail.get(trailer + 6)?);
    let refs = usize::from(*tail.get(trailer + 7)?);
    if !(1..=8).contains(&width) || !(1..=8).contains(&refs) { return None; }
    let count = integer(tail, trailer+8, 8)?;
    let root = integer(tail, trailer+16, 8)?;
    let table = integer(tail, trailer+24, 8)?;
    if !(1..=MAX_OBJECTS).contains(&count) || root >= count || table < HEADER.len()
        || Some(table) != (length-TRAILER_BYTES).checked_sub(count*width) { return None; }
    let table_relative = table.checked_sub(origin)?;
    let mut starts = Vec::with_capacity(count);
    for i in 0..count {
        let at = integer(tail, table_relative+i*width, width)?;
        if !(HEADER.len()..table).contains(&at) { return None; }
        starts.push(at);
    }
    let mut sorted = starts.clone();
    sorted.sort_unstable();
    if sorted.windows(2).any(|p| p[0] == p[1]) { return None; }
    let spans = starts.into_iter().map(|start| {
        let next = sorted.partition_point(|&at| at <= start);
        (start, sorted.get(next).copied().unwrap_or(table)-start)
    }).collect();
    Some(Layout { spans, root, refs })
}

fn integer(bytes: &[u8], at: usize, width: usize) -> Option<usize> {
    if !(1..=8).contains(&width) { return None; }
    let part = bytes.get(at..at.checked_add(width)?)?;
    let value = part.iter().fold(0u64, |value, &byte| (value << 8) | u64::from(byte));
    usize::try_from(i64::try_from(value).ok()?).ok()
}

fn object(prefix: &[u8], full_len: usize, kind: u8, maximum: usize) -> Option<(usize, usize)> {
    let marker = *prefix.first()?;
    if marker >> 4 != kind { return None; }
    let mut start = 1;
    let mut count = usize::from(marker & 15);
    if count == 15 {
        let tag = *prefix.get(start)?;
        if tag >> 4 != 1 || tag & 15 > 3 { return None; }
        let width = 1 << (tag & 15);
        start += 1;
        count = integer(prefix, start, width)?;
        start += width;
    }
    (count <= maximum && start <= full_len).then_some((start, count))
}

pub struct FileRange<'a> {
    pub path: &'a str,
    pub name: Range<usize>,
    pub data: Range<usize>,
}

fn decode_ranges<'a>(layout: &Layout, prefix: impl Fn(usize) -> Option<&'a [u8]>) -> Option<Vec<FileRange<'a>>> {
    let root = prefix(layout.root)?;
    let root_len = layout.spans[layout.root].1;
    let (start, count) = object(root, root_len, DICTIONARY, MOST_FILES)?;
    if root_len-start != count*layout.refs*2 { return None; }
    let values = start+count*layout.refs;
    let mut remaining = MOST_TOTAL_BYTES;
    let mut names = HashSet::with_capacity(count);
    let mut files = Vec::with_capacity(count);
    for i in 0..count {
        let key = integer(root, start+i*layout.refs, layout.refs)?;
        let value = integer(root, values+i*layout.refs, layout.refs)?;
        let (key_at, key_len) = *layout.spans.get(key)?;
        let (v_at, v_len) = *layout.spans.get(value)?;
        let key_prefix = prefix(key)?;
        let (name_off, name_len) = object(key_prefix, key_len, ASCII_STRING, MOST_NAME_BYTES)?;
        if key_len-name_off != name_len { return None; }
        let path = std::str::from_utf8(key_prefix.get(name_off..name_off+name_len)?).ok()?;
        if !allowed_path(path) || !names.insert(path.to_ascii_lowercase()) { return None; }
        let limit = if path.starts_with("assets/") { MOST_ASSET_BYTES } else { MOST_FILE_BYTES };
        let (data_off, data_len) = object(prefix(value)?, v_len, DATA, remaining.min(limit))?;
        if v_len-data_off != data_len { return None; }
        remaining -= data_len;
        files.push(FileRange { path, name: key_at+name_off..key_at+name_off+name_len, data: v_at+data_off..v_at+data_off+data_len });
    }
    Some(files)
}

pub fn complete_ranges(bytes: &[u8]) -> Option<Vec<FileRange<'_>>> {
    let tail = bytes.get(bytes.len()-MAX_TAIL.min(bytes.len())..)?;
    let layout = layout(bytes.get(..HEADER.len())?, tail, bytes.len())?;
    decode_ranges(&layout, |index| {
        let &(start, _) = layout.spans.get(index)?;
        bytes.get(start..start+layout.prefix_len(index))
    })
}

pub fn sparse_ranges(bytes: &[u8], length: usize) -> Option<Vec<FileRange<'_>>> {
    let (head, rest) = bytes.split_at_checked(HEADER.len())?;
    let (tail, mut rest) = rest.split_at_checked(MAX_TAIL.min(length))?;
    let layout = layout(head, tail, length)?;
    let mut prefixes = Vec::with_capacity(layout.spans.len());
    for i in 0..layout.spans.len() {
        let (head, more) = rest.split_at_checked(layout.prefix_len(i))?;
        prefixes.push(head);
        rest = more;
    }
    if !rest.is_empty() { return None; }
    decode_ranges(&layout, |index| prefixes.get(index).copied())
}

pub fn decode(bytes: &[u8]) -> Option<BTreeMap<&str, &[u8]>> {
    complete_ranges(bytes)?.into_iter().map(|file| Some((file.path, bytes.get(file.data)?))).collect()
}
