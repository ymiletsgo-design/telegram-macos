use telegram_studio_snapshot::{FileRange, MAX_TAIL, MOST_BYTES, complete_ranges, layout, sparse_ranges};

fn put(output: &mut [u8], at: usize, value: usize) -> Option<()> {
    let start = at.checked_mul(4)?;
    let end = start.checked_add(4)?;
    output.get_mut(start..end)?.copy_from_slice(&u32::try_from(value).ok()?.to_ne_bytes());
    Some(())
}

fn emit(output: &mut [u8], files: &[FileRange<'_>]) -> Option<()> {
    put(output, 0, files.len())?;
    for (index, file) in files.iter().enumerate() {
        let base = 1 + index * 4;
        put(output, base, file.name.start)?;
        put(output, base + 1, file.name.len())?;
        put(output, base + 2, file.data.start)?;
        put(output, base + 3, file.data.len())?;
    }
    Some(())
}

fn meta_inner(length: u64, input: &[u8], output: &mut [u8]) -> Option<()> {
    let length = usize::try_from(length).ok()?;
    if length > MOST_BYTES || input.len() != 8 + MAX_TAIL.min(length) {
        return None;
    }
    let (header, tail) = input.split_at_checked(8)?;
    let layout = layout(header, tail, length)?;
    put(output, 0, layout.spans().len())?;
    put(output, 1, layout.root())?;
    for (index, &(offset, span_len)) in layout.spans().iter().enumerate() {
        put(output, 2 + index * 2, offset)?;
        put(output, 3 + index * 2, span_len)?;
    }
    Some(())
}

fn meta(length: u64, input: &[u8], output: &mut [u8]) -> bool {
    meta_inner(length, input, output).is_some()
}

fn sparse(length: u64, input: &[u8], output: &mut [u8]) -> bool {
    let Ok(length) = usize::try_from(length) else {
        return false;
    };
    let Some(files) = sparse_ranges(input, length) else {
        return false;
    };
    emit(output, &files).is_some()
}

fn complete(_: u64, input: &[u8], output: &mut [u8]) -> bool {
    let Some(files) = complete_ranges(input) else {
        return false;
    };
    emit(output, &files).is_some()
}

loom_bridge::border! {
    fill telegram_studio_snapshot_meta = meta;
    fill telegram_studio_snapshot_ranges = sparse;
    fill telegram_studio_snapshot_plan = complete;
}
