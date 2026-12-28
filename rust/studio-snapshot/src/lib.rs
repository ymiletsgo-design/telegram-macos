#![forbid(unsafe_code)]

use std::{collections::BTreeMap, ops::Range};

const MOST_FILES: usize = 192;
const MOST_OBJECTS: usize = MOST_FILES * 2 + 1;
const MOST_TOTAL_BYTES: usize = 16 << 20;
const MOST_FILE_BYTES: usize = 128 * 1024;
const MOST_ASSET_BYTES: usize = 4 << 20;
const MOST_NAME_BYTES: usize = 200;
const HEADER: &[u8] = b"bplist00";
const TRAILER_BYTES: usize = 32;
const DATA: u8 = 4;
const ASCII_STRING: u8 = 5;
const DICTIONARY: u8 = 13;
const MAX_LENGTH_HEADER: usize = 10;
const MAX_KEY_PREFIX: usize = MAX_LENGTH_HEADER + MOST_NAME_BYTES;
const MAX_DICT_PREFIX: usize = MAX_LENGTH_HEADER + MOST_FILES * 16;
const ASSET_EXTENSIONS: [&str; 11] = ["png", "jpg", "jpeg", "usdz", "obj", "glb", "gltf", "wav", "caf", "m4a", "aac"];

pub const MOST_BYTES: usize = MOST_TOTAL_BYTES + (64 << 10);
pub const MAX_TAIL: usize = TRAILER_BYTES + MOST_OBJECTS * 8;

pub struct Layout {
    spans: Vec<(usize, usize)>,
    root: usize,
    refs: usize,
}

impl Layout {
    pub fn spans(&self) -> &[(usize, usize)] {
        &self.spans
    }

    pub fn root(&self) -> usize {
        self.root
    }

    pub fn prefix_len(&self, index: usize, marker: u8) -> usize {
        let cap = if index == self.root {
            MAX_DICT_PREFIX
        } else if marker >> 4 == ASCII_STRING {
            MAX_KEY_PREFIX
        } else {
            MAX_LENGTH_HEADER
        };
        self.spans[index].1.min(cap)
    }
}

pub struct FileRange<'a> {
    pub path: &'a str,
    pub name: Range<usize>,
    pub data: Range<usize>,
}

fn integer(bytes: &[u8], at: usize, width: usize) -> Option<usize> {
    if !(1..=8).contains(&width) {
        return None;
    }
    let part = bytes.get(at..at.checked_add(width)?)?;
    let value = part.iter().fold(0u64, |value, &byte| (value << 8) | u64::from(byte));
    usize::try_from(i64::try_from(value).ok()?).ok()
}

fn object(prefix: &[u8], full_len: usize, kind: u8, maximum: usize) -> Option<(usize, usize)> {
    let marker = *prefix.first()?;
    if marker >> 4 != kind {
        return None;
    }
    let mut start = 1;
    let mut count = usize::from(marker & 15);
    if count == 15 {
        let tag = *prefix.get(start)?;
        if tag >> 4 != 1 || tag & 15 > 3 {
            return None;
        }
        let width = 1 << (tag & 15);
        start += 1;
        count = integer(prefix, start, width)?;
        start += width;
    }
    (count <= maximum && start <= full_len).then_some((start, count))
}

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

pub fn layout(header: &[u8], tail: &[u8], length: usize) -> Option<Layout> {
    if !(HEADER.len() + TRAILER_BYTES + 1..=MOST_BYTES).contains(&length)
        || header != HEADER
        || tail.len() != MAX_TAIL.min(length)
    {
        return None;
    }
    let trailer = tail.len() - TRAILER_BYTES;
    let offset_width = usize::from(tail[trailer + 6]);
    let refs = usize::from(tail[trailer + 7]);
    if !(1..=8).contains(&offset_width) || !(1..=8).contains(&refs) {
        return None;
    }
    let objects = integer(tail, trailer + 8, 8)?;
    if !(1..=MOST_OBJECTS).contains(&objects) {
        return None;
    }
    let root = integer(tail, trailer + 16, 8)?;
    let table = integer(tail, trailer + 24, 8)?;
    let file_trailer = length - TRAILER_BYTES;
    let table_bytes = objects * offset_width;
    if root >= objects || table < HEADER.len() || Some(table) != file_trailer.checked_sub(table_bytes) {
        return None;
    }
    let table_relative = trailer.checked_sub(table_bytes)?;
    let mut spans = Vec::with_capacity(objects);
    for index in 0..objects {
        let offset = integer(tail, table_relative + index * offset_width, offset_width)?;
        if !(HEADER.len()..table).contains(&offset) {
            return None;
        }
        spans.push((offset, 0));
    }
    if spans.windows(2).all(|pair| pair[0].0 < pair[1].0) {
        for index in 0..objects {
            let end = spans.get(index + 1).map_or(table, |next| next.0);
            spans[index].1 = end - spans[index].0;
        }
    } else {
        let mut order: Vec<_> = (0..objects).collect();
        order.sort_unstable_by_key(|&index| spans[index].0);
        for (at, &index) in order.iter().enumerate() {
            let end = order.get(at + 1).map_or(table, |&next| spans[next].0);
            let span_len = end.checked_sub(spans[index].0)?;
            if span_len == 0 {
                return None;
            }
            spans[index].1 = span_len;
        }
    }
    Some(Layout { spans, root, refs })
}

fn decode_ranges<'a>(layout: &Layout, prefix: impl Fn(usize) -> Option<&'a [u8]>) -> Option<Vec<FileRange<'a>>> {
    let root = prefix(layout.root)?;
    let root_len = layout.spans[layout.root].1;
    let (start, count) = object(root, root_len, DICTIONARY, MOST_FILES)?;
    if root_len - start != count * layout.refs * 2 {
        return None;
    }
    let values = start + count * layout.refs;
    let mut remaining = MOST_TOTAL_BYTES;
    let mut files: Vec<FileRange<'a>> = Vec::with_capacity(count);
    for index in 0..count {
        let offset = index * layout.refs;
        let key = integer(root, start + offset, layout.refs)?;
        let value = integer(root, values + offset, layout.refs)?;
        let (key_at, key_len) = *layout.spans.get(key)?;
        let (value_at, value_len) = *layout.spans.get(value)?;
        let key_prefix = prefix(key)?;
        let (name_off, name_len) = object(key_prefix, key_len, ASCII_STRING, MOST_NAME_BYTES)?;
        if key_len - name_off != name_len {
            return None;
        }
        let path = std::str::from_utf8(key_prefix.get(name_off..name_off + name_len)?).ok()?;
        if !allowed_path(path) {
            return None;
        }
        if count <= 16 && files.iter().any(|existing| existing.path.eq_ignore_ascii_case(path)) {
            return None;
        }
        let limit = if path.starts_with("assets/") { MOST_ASSET_BYTES } else { MOST_FILE_BYTES };
        let (data_off, data_len) = object(prefix(value)?, value_len, DATA, remaining.min(limit))?;
        if value_len - data_off != data_len {
            return None;
        }
        remaining -= data_len;
        files.push(FileRange {
            path,
            name: key_at + name_off..key_at + name_off + name_len,
            data: value_at + data_off..value_at + data_off + data_len,
        });
    }
    if count > 16 {
        let mut names: Vec<_> = files.iter().map(|file| file.path).collect();
        names.sort_unstable_by(|a, b| {
            a.len().cmp(&b.len()).then_with(|| {
                a.bytes().map(|byte| byte.to_ascii_lowercase()).cmp(b.bytes().map(|byte| byte.to_ascii_lowercase()))
            })
        });
        if names.windows(2).any(|pair| pair[0].eq_ignore_ascii_case(pair[1])) {
            return None;
        }
    }
    Some(files)
}

pub fn complete_ranges(bytes: &[u8]) -> Option<Vec<FileRange<'_>>> {
    let tail = bytes.get(bytes.len() - MAX_TAIL.min(bytes.len())..)?;
    let layout = layout(bytes.get(..HEADER.len())?, tail, bytes.len())?;
    decode_ranges(&layout, |index| {
        let &(start, _) = layout.spans.get(index)?;
        let marker = *bytes.get(start)?;
        bytes.get(start..start + layout.prefix_len(index, marker))
    })
}

pub fn sparse_ranges(bytes: &[u8], length: usize) -> Option<Vec<FileRange<'_>>> {
    let (head, rest) = bytes.split_at_checked(HEADER.len())?;
    let (tail, mut rest) = rest.split_at_checked(MAX_TAIL.min(length))?;
    let layout = layout(head, tail, length)?;
    let mut prefixes = Vec::with_capacity(layout.spans.len());
    for index in 0..layout.spans.len() {
        let (piece, more) = rest.split_at_checked(layout.prefix_len(index, *rest.first()?))?;
        prefixes.push(piece);
        rest = more;
    }
    if !rest.is_empty() {
        return None;
    }
    decode_ranges(&layout, |index| prefixes.get(index).copied())
}

pub fn decode(bytes: &[u8]) -> Option<BTreeMap<&str, &[u8]>> {
    complete_ranges(bytes)?.into_iter().map(|file| Some((file.path, bytes.get(file.data)?))).collect()
}
