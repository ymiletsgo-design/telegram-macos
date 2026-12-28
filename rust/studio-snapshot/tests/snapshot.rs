use std::collections::{BTreeMap, HashSet};
use telegram_studio_snapshot::{allowed_path, complete_ranges, decode, layout, sparse_ranges, MAX_TAIL, MOST_BYTES};

fn object(kind: u8, content: &[u8], count: usize) -> Vec<u8> {
    let mut bytes = vec![kind << 4 | 15, 0x12];
    bytes.extend((count as u32).to_be_bytes());
    bytes.extend(content);
    bytes
}

fn object_with_width(kind: u8, content: &[u8], count: usize, width_code: u8) -> Vec<u8> {
    let width = 1usize << width_code;
    let mut bytes = vec![kind << 4 | 15, 0x10 | width_code];
    let raw = (count as u64).to_be_bytes();
    bytes.extend(&raw[8 - width..]);
    bytes.extend(content);
    bytes
}

fn snapshot(path: &str, data: &[u8]) -> Vec<u8> {
    let mut bytes = b"bplist00".to_vec();
    let mut starts = vec![bytes.len()];
    bytes.extend([0xd1, 1, 2]);
    starts.push(bytes.len());
    bytes.extend([0x5f, 0x10, path.len() as u8]);
    bytes.extend(path.as_bytes());
    starts.push(bytes.len());
    bytes.push(0x40 | data.len() as u8);
    bytes.extend(data);
    let table = bytes.len() as u64;
    bytes.extend(starts.iter().map(|&start| start as u8));
    bytes.extend([0, 0, 0, 0, 0, 0, 1, 1]);
    for word in [3, 0, table] {
        bytes.extend(word.to_be_bytes());
    }
    bytes
}

fn saved_raw(names: &[&[u8]], data: &[u8], spare: &[u8], extra_starts: &[usize], reverse_offsets: bool) -> Vec<u8> {
    let count = names.len();
    let value = count as u16 + 1;
    let mut references: Vec<u8> = (1..=count as u16).flat_map(u16::to_be_bytes).collect();
    references.extend((0..count).flat_map(|_| value.to_be_bytes()));
    let mut objects = vec![object(13, &references, count)];
    objects.extend(names.iter().map(|name| object(5, name, name.len())));
    let mut last = object(4, data, data.len());
    last.extend(spare);
    objects.push(last);
    let mut bytes = b"bplist00".to_vec();
    let mut starts = Vec::new();
    for one in objects {
        starts.push(bytes.len());
        bytes.extend(one);
    }
    let extra: Vec<usize> = extra_starts.iter().map(|&index| starts[index]).collect();
    starts.extend(extra);
    if reverse_offsets {
        let mut order: Vec<usize> = (0..starts.len()).collect();
        order.reverse();
        let mut rebuilt = b"bplist00".to_vec();
        let mut raw_objects: Vec<Vec<u8>> = Vec::new();
        for index in 0..starts.len() {
            let start = starts[index];
            let end = if index + 1 < starts.len() { starts[index + 1] } else { bytes.len() };
            raw_objects.push(bytes[start..end].to_vec());
        }
        let mut new_starts = vec![0usize; starts.len()];
        for index in order {
            new_starts[index] = rebuilt.len();
            rebuilt.extend(&raw_objects[index]);
        }
        bytes = rebuilt;
        starts = new_starts;
    }
    let table = bytes.len() as u64;
    bytes.extend(starts.iter().flat_map(|&start| (start as u32).to_be_bytes()));
    bytes.extend([0, 0, 0, 0, 0, 0, 4, 2]);
    for word in [starts.len() as u64, 0, table] {
        bytes.extend(word.to_be_bytes());
    }
    bytes
}

fn saved(names: &[String], data: &[u8], spare: &[u8], extra_starts: &[usize]) -> Vec<u8> {
    let raw: Vec<&[u8]> = names.iter().map(String::as_bytes).collect();
    saved_raw(&raw, data, spare, extra_starts, false)
}

fn names(count: usize, folder: &str, extension: &str) -> Vec<String> {
    (0..count).map(|index| format!("{folder}/{index}.{extension}")).collect()
}

fn build_sparse_packet(bytes: &[u8]) -> Option<Vec<u8>> {
    let length = bytes.len();
    let header = bytes.get(..8)?;
    let tail = bytes.get(length - MAX_TAIL.min(length)..)?;
    let info = layout(header, tail, length)?;
    let mut packet = Vec::with_capacity(8 + tail.len() + info.spans().len() * 24);
    packet.extend_from_slice(header);
    packet.extend_from_slice(tail);
    for (index, &(offset, span_len)) in info.spans().iter().enumerate() {
        let marker = *bytes.get(offset)?;
        let take = info.prefix_len(index, marker);
        assert_eq!(
            take,
            span_len.min(if index == info.root() {
                10 + 192 * 16
            } else if marker >> 4 == 5 {
                210
            } else {
                10
            })
        );
        packet.extend_from_slice(bytes.get(offset..offset + take)?);
    }
    Some(packet)
}

fn reference_decode(bytes: &[u8]) -> Option<BTreeMap<&str, &[u8]>> {
    fn int_at(bytes: &[u8], offset: usize, width: usize, end: usize) -> Option<usize> {
        if offset > end || width > end - offset {
            return None;
        }
        let mut value = 0u64;
        for &byte in &bytes[offset..offset + width] {
            value = (value << 8) | u64::from(byte);
        }
        usize::try_from(i64::try_from(value).ok()?).ok()
    }
    if !(41..=MOST_BYTES).contains(&bytes.len()) || !bytes.starts_with(b"bplist00") {
        return None;
    }
    let trailer = bytes.len() - 32;
    let offset_width = usize::from(bytes[trailer + 6]);
    let ref_width = usize::from(bytes[trailer + 7]);
    if !(1..=8).contains(&offset_width) || !(1..=8).contains(&ref_width) {
        return None;
    }
    let object_count = int_at(bytes, trailer + 8, 8, bytes.len())?;
    if !(1..=192 * 2 + 1).contains(&object_count) {
        return None;
    }
    let root = int_at(bytes, trailer + 16, 8, bytes.len())?;
    let table = int_at(bytes, trailer + 24, 8, bytes.len())?;
    if root >= object_count || table < 8 || Some(table) != trailer.checked_sub(object_count * offset_width) {
        return None;
    }
    let mut starts = Vec::with_capacity(object_count);
    for i in 0..object_count {
        let offset = int_at(bytes, table + i * offset_width, offset_width, trailer)?;
        if !(8..table).contains(&offset) {
            return None;
        }
        starts.push(offset);
    }
    let mut sorted = starts.clone();
    sorted.sort_unstable();
    if sorted.windows(2).any(|pair| pair[0] == pair[1]) {
        return None;
    }
    let read_object = |index: usize, kind: u8, maximum: usize| -> Option<(usize, usize, usize)> {
        let marker = *starts.get(index)?;
        let pos = sorted.binary_search(&marker).ok()?;
        let end = sorted.get(pos + 1).copied().unwrap_or(table);
        if marker >= end || bytes[marker] >> 4 != kind {
            return None;
        }
        let mut content = marker + 1;
        let mut count = usize::from(bytes[marker] & 15);
        if count == 15 {
            if content >= end || bytes[content] >> 4 != 1 || bytes[content] & 15 > 3 {
                return None;
            }
            let width = 1usize << (bytes[content] & 15);
            content += 1;
            count = int_at(bytes, content, width, end)?;
            content += width;
        }
        (count <= maximum).then_some((content, count, end))
    };
    let dict = read_object(root, 13, 192)?;
    if dict.1 > (dict.2 - dict.0) / (2 * ref_width) || dict.2 - dict.0 != dict.1 * 2 * ref_width {
        return None;
    }
    let values_base = dict.0 + dict.1 * ref_width;
    let mut files = BTreeMap::new();
    let mut seen = HashSet::new();
    let mut remaining = 16 << 20;
    for i in 0..dict.1 {
        let off = i * ref_width;
        let key = int_at(bytes, dict.0 + off, ref_width, values_base)?;
        let val = int_at(bytes, values_base + off, ref_width, dict.2)?;
        let name = read_object(key, 5, 200)?;
        if name.2 - name.0 != name.1 {
            return None;
        }
        let slice = &bytes[name.0..name.2];
        if !slice.is_ascii() {
            return None;
        }
        let path = std::str::from_utf8(slice).ok()?;
        if !allowed_path(path) || !seen.insert(path.to_ascii_lowercase()) {
            return None;
        }
        let limit = if path.starts_with("assets/") { 4 << 20 } else { 128 * 1024 };
        let data = read_object(val, 4, remaining.min(limit))?;
        if data.2 - data.0 != data.1 {
            return None;
        }
        files.insert(path, &bytes[data.0..data.2]);
        remaining -= data.1;
    }
    Some(files)
}

fn assert_all_paths_match(bytes: &[u8]) {
    let expected = reference_decode(bytes);
    let actual_decode = decode(bytes);
    let actual_complete = complete_ranges(bytes)
        .map(|ranges| ranges.into_iter().map(|file| (file.path, &bytes[file.data])).collect::<BTreeMap<_, _>>());
    let actual_sparse = build_sparse_packet(bytes).and_then(|packet| {
        let ranges = sparse_ranges(&packet, bytes.len())?;
        let mut map = BTreeMap::new();
        for file in ranges {
            assert_eq!(std::str::from_utf8(&bytes[file.name.clone()]).ok()?, file.path);
            map.insert(std::str::from_utf8(&bytes[file.name]).ok()?, &bytes[file.data]);
        }
        Some(map)
    });
    assert_eq!(actual_decode, expected, "decode mismatch on {} bytes", bytes.len());
    assert_eq!(actual_complete, expected, "complete_ranges mismatch on {} bytes", bytes.len());
    assert_eq!(actual_sparse, expected, "sparse_ranges mismatch on {} bytes", bytes.len());
}

#[test]
fn a_saved_file_is_read_back() {
    let bytes = snapshot("documents/main.loom", b"text");
    assert_all_paths_match(&bytes);
    let files = decode(&bytes).unwrap();
    assert_eq!(files.into_iter().collect::<Vec<_>>(), [("documents/main.loom", &b"text"[..])]);
}

#[test]
fn a_foreign_path_or_a_cut_file_is_refused() {
    assert_all_paths_match(&snapshot("documents/../plugin.json", b""));
    assert!(decode(&snapshot("documents/../plugin.json", b"")).is_none());
    let bytes = snapshot("plugin.json", b"{}");
    assert_all_paths_match(&bytes);
    assert!(decode(&bytes).is_some());
    for length in 0..bytes.len() {
        assert_all_paths_match(&bytes[..length]);
        assert!(decode(&bytes[..length]).is_none(), "{length}");
    }
}

#[test]
fn paths_of_a_studio() {
    for path in [
        "plugin.json",
        "documents/a/b/c.loom",
        "l10n/en.json",
        "tests/a.mock.json",
        "tests/a.test.loom",
        "assets/A.PNG",
        "assets/m.usdz",
        "assets/m.glb",
        "assets/s.aac",
    ] {
        assert!(allowed_path(path), "{path}");
    }
    for path in [
        "",
        ".a",
        "PLUGIN.JSON",
        "documents/a.test.loom",
        "documents/a.mock.loom",
        "documents/a/b/c/d.loom",
        "documents//a.loom",
        "l10n/a/en.json",
        "tests/a/b.mock.json",
        "assets/a.gif",
        "assets/png",
        "assets/sub/a.png",
        "a/b/c/d/e",
        "documents/a\\b.loom",
        "documents/a b.loom",
        "documents/é.loom",
        "documents/\0a.loom",
    ] {
        assert!(!allowed_path(path), "{path}");
    }
    let exact_200 = format!("documents/{}.loom", "a".repeat(185));
    let exact_201 = format!("documents/{}.loom", "a".repeat(186));
    assert_eq!(exact_200.len(), 200);
    assert_eq!(exact_201.len(), 201);
    assert!(allowed_path(&exact_200));
    assert!(!allowed_path(&exact_201));
}

#[test]
fn every_limit_of_a_snapshot_holds() {
    let one = [String::from("plugin.json")];
    let empty_dict = saved(&[], b"", b"", &[]);
    assert_all_paths_match(&empty_dict);
    assert!(decode(&saved(&one, b"{}", b"", &[])).is_some());
    assert!(decode(&saved(&one, b"{}", b"\0", &[])).is_none(), "a byte after the data");
    assert!(decode(&saved(&one, b"{}", b"", &[1])).is_none(), "two objects at one place");
    assert!(decode(&saved(&one, &vec![0; 128 * 1024], b"", &[])).is_some());
    assert!(decode(&saved(&one, &vec![0; 128 * 1024 + 1], b"", &[])).is_none());
    let asset = vec![0; 4 << 20];
    let four_assets = saved(&names(4, "assets", "png"), &asset, b"", &[]);
    assert_all_paths_match(&four_assets);
    assert!(decode(&four_assets).is_some(), "16 MiB together");
    assert!(decode(&saved(&names(5, "assets", "png"), &asset, b"", &[])).is_none());
    assert!(decode(&saved(&names(1, "assets", "png"), &vec![0; (4 << 20) + 1], b"", &[])).is_none());
    let many = names(192, "documents", "loom");
    let many_bytes = saved(&many, b"", b"", &[]);
    assert_all_paths_match(&many_bytes);
    assert_eq!(decode(&many_bytes).map(|files| files.len()), Some(192));
    assert!(decode(&saved(&names(193, "documents", "loom"), b"", b"", &[])).is_none());
    let mut bytes = saved(&many, b"", b"x", &[]);
    assert_all_paths_match(&bytes);
    assert!(decode(&bytes).is_none());
    bytes = saved(&many, b"", b"", &[0]);
    assert_all_paths_match(&bytes);
    assert!(decode(&bytes).is_none(), "386 objects");
    for path in ["documents/a./b.loom", "documents/a.mock.loom", "documents/a.loom.", "tests/a.loom"] {
        assert!(!allowed_path(path), "{path}");
    }
}

#[test]
fn utf8_case_duplicates_and_unsorted_offsets_match_exactly() {
    let valid_unsorted = saved_raw(&[b"plugin.json", b"documents/main.loom", b"assets/A.PNG"], b"ok", b"", &[], true);
    assert_all_paths_match(&valid_unsorted);
    assert_eq!(decode(&valid_unsorted).unwrap().len(), 3);

    for bad_name in [
        &b"documents/\xc3\xa9.loom"[..],
        &b"documents/\xff.loom"[..],
        &b"documents/\xc3.loom"[..],
        &b"documents/\xed\xa0\x80.loom"[..],
        &b"documents/\x00.loom"[..],
    ] {
        let bytes = saved_raw(&[bad_name], b"x", b"", &[], false);
        assert_all_paths_match(&bytes);
        assert!(decode(&bytes).is_none());
    }

    let dup_small = saved_raw(&[b"documents/a.loom", b"documents/A.loom"], b"x", b"", &[], false);
    assert_all_paths_match(&dup_small);
    assert!(decode(&dup_small).is_none());

    let mut dup_many_owned = names(18, "documents", "loom");
    dup_many_owned.push(String::from("documents/0.LOOM"));
    let dup_many: Vec<&[u8]> = dup_many_owned.iter().map(String::as_bytes).collect();
    let dup_many_bytes = saved_raw(&dup_many, b"x", b"", &[], false);
    assert_all_paths_match(&dup_many_bytes);
    assert!(decode(&dup_many_bytes).is_none());

    let mut unique_many_owned = names(18, "documents", "loom");
    unique_many_owned.push(String::from("assets/Banner.PNG"));
    unique_many_owned.push(String::from("assets/ICON.jpg"));
    let unique_many: Vec<&[u8]> = unique_many_owned.iter().map(String::as_bytes).collect();
    let unique_many_bytes = saved_raw(&unique_many, b"payload", b"", &[], true);
    assert_all_paths_match(&unique_many_bytes);
    assert_eq!(decode(&unique_many_bytes).unwrap().len(), 20);
}

#[test]
fn malformed_headers_lengths_widths_and_sparse_packets_are_refused() {
    let mut bytes = b"bplist00".to_vec();
    let mut starts = vec![bytes.len()];
    bytes.extend(object_with_width(13, &[1, 2], 1, 3));
    starts.push(bytes.len());
    bytes.extend(object_with_width(5, b"plugin.json", 11, 3));
    starts.push(bytes.len());
    bytes.extend(object_with_width(4, b"{}", 2, 3));
    let table = bytes.len() as u64;
    bytes.extend(starts.iter().map(|&start| start as u8));
    bytes.extend([0, 0, 0, 0, 0, 0, 1, 1]);
    for word in [3u64, 0, table] {
        bytes.extend(word.to_be_bytes());
    }
    assert_all_paths_match(&bytes);
    assert!(decode(&bytes).is_some());

    let mut bad_tag = bytes.clone();
    bad_tag[9] = 0x14;
    assert_all_paths_match(&bad_tag);
    assert!(decode(&bad_tag).is_none());

    let mut overflow_count = bytes.clone();
    overflow_count[10] = 0x80;
    assert_all_paths_match(&overflow_count);
    assert!(decode(&overflow_count).is_none());

    let mut bad_root = bytes.clone();
    let trailer = bad_root.len() - 32;
    bad_root[trailer + 16..trailer + 24].copy_from_slice(&1u64.to_be_bytes());
    assert_all_paths_match(&bad_root);
    assert!(decode(&bad_root).is_none());

    let mut bad_width = bytes.clone();
    bad_width[trailer + 6] = 9;
    assert_all_paths_match(&bad_width);
    assert!(decode(&bad_width).is_none());

    let mut packet = build_sparse_packet(&bytes).unwrap();
    assert!(sparse_ranges(&packet, bytes.len()).is_some());
    assert!(sparse_ranges(&packet, bytes.len() + 1).is_none());
    packet.push(0);
    assert!(sparse_ranges(&packet, bytes.len()).is_none());
    packet.truncate(packet.len() - 2);
    assert!(sparse_ranges(&packet, bytes.len()).is_none());

    let mut large = saved(&names(1, "assets", "png"), &vec![7; 64 * 1024], b"", &[]);
    assert_all_paths_match(&large);
    let mut large_packet = build_sparse_packet(&large).unwrap();
    assert!(large_packet.len() < 4096);
    assert!(sparse_ranges(&large_packet, large.len()).is_some());
    large_packet[0] = b'X';
    assert!(sparse_ranges(&large_packet, large.len()).is_none());

    large.push(0);
    assert_all_paths_match(&large);
    assert!(decode(&large).is_none());

    let oversized_len = MOST_BYTES + 1;
    let fake_tail = vec![0u8; MAX_TAIL];
    assert!(layout(b"bplist00", &fake_tail, oversized_len).is_none());
}
