use telegram_studio_snapshot::{complete_ranges, layout, sparse_ranges, FileRange, MAX_TAIL, MOST_BYTES};

fn put(output: &mut [u8], at: usize, value: usize) -> Option<()> {
    output.get_mut(at*4..at*4+4)?.copy_from_slice(&u32::try_from(value).ok()?.to_ne_bytes());
    Some(())
}
fn emit(output: &mut [u8], files: &[FileRange<'_>]) -> Option<()> {
    put(output, 0, files.len())?;
    for (i,file) in files.iter().enumerate() {
        for (j,v) in [file.name.start,file.name.len(),file.data.start,file.data.len()].into_iter().enumerate() {
            put(output,1+i*4+j,v)?;
        }
    }
    Some(())
}
fn probe(length: u64, input: &[u8], output: &mut [u8]) -> bool {
    probe_inner(length, input, output).is_some()
}
fn probe_inner(length: u64, input: &[u8], output: &mut [u8]) -> Option<()> {
    let length=usize::try_from(length).ok()?;
    if length > MOST_BYTES || input.len()!=8+MAX_TAIL.min(length) { return None; }
    let (header,tail)=input.split_at_checked(8)?;
    let layout=layout(header,tail,length)?;
    put(output,0,layout.spans().len())?;
    put(output,1,layout.root())?;
    for (i,&(s,n)) in layout.spans().iter().enumerate() {
        put(output,2+2*i,s)?;
        put(output,3+2*i,n)?;
    }
    Some(())
}
fn sparse(length: u64, input: &[u8], output: &mut [u8]) -> bool {
    let Ok(length)=usize::try_from(length) else{return false;};
    let Some(files)=sparse_ranges(input,length) else{return false;};
    emit(output,&files).is_some()
}
fn complete(_: u64, input: &[u8], output: &mut [u8]) -> bool {
    let Some(files)=complete_ranges(input) else{return false;};
    emit(output,&files).is_some()
}
loom_bridge::border! {
    fill telegram_studio_snapshot_meta = probe;
    fill telegram_studio_snapshot_ranges = sparse;
    fill telegram_studio_snapshot_plan = complete;
}
