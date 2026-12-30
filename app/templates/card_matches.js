function carPeriod(versions) {
  if (!versions.length || versions.some(v=>!v.start)) return '';
  const first = versions.map(v=>v.start.slice(0,4)).sort()[0];
  const last = versions.every(v=>v.end) ? versions.map(v=>v.end.slice(0,4)).sort().at(-1) : '…';
  return first+'–'+last;
}

// Для объёма двигателя важна десятичная точка. В годах и кодах его не ищем.
function matchesCar(car, terms) {
  const clean = text => text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu,'');
  const fields = [car.lookup,car.model,car.variant,car.power,car.features||'',...car.engines.split(',')].map(clean);
  if (fields[0]==='volkswagen') fields.push('vw');
  return terms.every(term=>{
    if (/^(19|20)\d{2}$/.test(term)) {
      return !!car.start && car.start.slice(0,4)<=term && (!car.end || car.end.slice(0,4)>=term)
             && Number(term)<=new Date().getFullYear();
    }
    const volume = /^(\d[.,]\d+)(.*)$/.exec(term);
    if (volume) {
      const expected = volume[1].replace(',','.');
      const variant = car.variant.toLowerCase().replaceAll(',','.');
      return Array.from(variant.matchAll(/\d+\.\d+/g)).some(m=>
        m[0]===expected && clean(variant.slice(m.index+m[0].length)).startsWith(clean(volume[2])));
    }
    return fields.some(field=>field.includes(clean(term)));
  });
}
