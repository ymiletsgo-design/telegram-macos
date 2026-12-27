use telegram_studio_snapshot::{complete_ranges, decode, layout, sparse_ranges, MAX_TAIL};

const EMPTY: &[u8] = &[
    98, 112, 108, 105, 115, 116, 48, 48, 208, 8, 0, 0, 0, 0, 0, 0,
    1, 1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 9,
];
const VALID: &[u8] = &[
    98, 112, 108, 105, 115, 116, 48, 48, 212, 1, 2, 3, 4, 5, 6, 7,
    8, 92, 97, 115, 115, 101, 116, 115, 47, 65, 46, 80, 78, 71, 95, 16,
    19, 100, 111, 99, 117, 109, 101, 110, 116, 115, 47, 109, 97, 105, 110, 46,
    108, 111, 111, 109, 91, 112, 108, 117, 103, 105, 110, 46, 106, 115, 111, 110,
    95, 16, 17, 116, 101, 115, 116, 115, 47, 97, 46, 109, 111, 99, 107, 46,
    106, 115, 111, 110, 66, 0, 255, 69, 104, 101, 108, 108, 111, 66, 123, 125,
    64, 8, 17, 30, 52, 64, 84, 87, 93, 96, 0, 0, 0, 0, 0, 0,
    1, 1, 0, 0, 0, 0, 0, 0, 0, 9, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 97,
];
const DUPLICATE: &[u8] = &[
    98, 112, 108, 105, 115, 116, 48, 48, 210, 1, 2, 3, 4, 95, 16, 16,
    100, 111, 99, 117, 109, 101, 110, 116, 115, 47, 65, 46, 108, 111, 111, 109,
    95, 16, 16, 100, 111, 99, 117, 109, 101, 110, 116, 115, 47, 97, 46, 108,
    111, 111, 109, 65, 120, 65, 121, 8, 13, 32, 51, 53, 0, 0, 0, 0,
    0, 0, 1, 1, 0, 0, 0, 0, 0, 0, 0, 5, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 55,
];
const PATH: &[u8] = &[
    98, 112, 108, 105, 115, 116, 48, 48, 209, 1, 2, 94, 46, 46, 47, 112,
    108, 117, 103, 105, 110, 46, 106, 115, 111, 110, 65, 120, 8, 11, 26, 0,
    0, 0, 0, 0, 0, 1, 1, 0, 0, 0, 0, 0, 0, 0, 3, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 28,
];

fn packet(input: &[u8]) -> Option<Vec<u8>> {
    let tail = input.get(input.len() - MAX_TAIL.min(input.len())..)?;
    let header = input.get(..8)?;
    let layout = layout(header, tail, input.len())?;
    let mut packet = header.to_vec();
    packet.extend_from_slice(tail);
    for (i, &(start, length)) in layout.spans().iter().enumerate() {
        let cap = if i == layout.root() { 10 + 192 * 16 } else if input[start] >> 4 == 5 { 210 } else { 10 };
        packet.extend_from_slice(input.get(start..start + cap.min(length))?);
    }
    Some(packet)
}

fn check(input: &[u8]) {
    let complete = complete_ranges(input);
    let sparse_packet = packet(input);
    let sparse = sparse_packet.as_ref().and_then(|p| sparse_ranges(p, input.len()));
    assert_eq!(complete.is_some(), sparse.is_some());
    if let (Some(a), Some(b)) = (complete, sparse) {
        assert_eq!(a.len(), b.len());
        for (x, y) in a.iter().zip(b.iter()) {
            assert_eq!(x.path, y.path);
            assert_eq!(x.name, y.name);
            assert_eq!(x.data, y.data);
        }
    }
}

#[test]
fn shared_decoder_on_valid_and_invalid_plists() {
    for data in [EMPTY, VALID, DUPLICATE, PATH] {
        check(data);
        for n in 0..data.len() {
            check(&data[..n]);
            for bit in [1, 16, 128] {
                let mut damaged = data.to_vec();
                damaged[n] ^= bit;
                check(&damaged);
            }
        }
    }
    assert_eq!(decode(EMPTY).unwrap().len(), 0);
    let files = decode(VALID).unwrap();
    assert_eq!(files["plugin.json"], b"{}");
    assert_eq!(files["assets/A.PNG"], b"\0\xff");
    assert_eq!(files["documents/main.loom"], b"hello");
    assert_eq!(files["tests/a.mock.json"], b"");
    assert!(decode(DUPLICATE).is_none());
    assert!(decode(PATH).is_none());
}

#[test]
fn sparse_transport_refuses_missing_and_extra_bytes() {
    let bytes = packet(VALID).unwrap();
    assert!(sparse_ranges(&bytes, VALID.len()).is_some());
    for end in 0..bytes.len() {
        assert!(sparse_ranges(&bytes[..end], VALID.len()).is_none());
    }
    let mut extra = bytes.clone();
    extra.push(0);
    assert!(sparse_ranges(&extra, VALID.len()).is_none());
    for length in [0, 40, VALID.len()-1, VALID.len()+1, usize::MAX] {
        assert!(sparse_ranges(&bytes, length).is_none());
    }
}
