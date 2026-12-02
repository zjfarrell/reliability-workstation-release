export type AnalysisMethod = {id: string; name: string; group: string; description: string; aliases: string; system?: boolean};

export const analysisMethods: AnalysisMethod[] = [
  {id: 'life', name: 'Life Data', group: 'Life and test data', description: 'Fit failure and censored lifetime observations.', aliases: 'Weibull survival probability distribution fitting'},
  {id: 'alt', name: 'Accelerated Life', group: 'Life and test data', description: 'Fit life data at accelerated stresses and estimate life at use conditions.', aliases: 'ALT temperature stress acceleration'},
  {id: 'explorer', name: 'Distribution Explorer', group: 'Life and test data', description: 'Explore distributions, compare parameters and simulate observations.', aliases: 'Weibull normal lognormal probability simulation'},
  {id: 'planning', name: 'Test Planning', group: 'Verification planning', description: 'Plan or evaluate reliability tests using targets, exposure and confidence.', aliases: 'sample size duration MTBF MTTF demonstration sequential'},
  {id: 'system', name: 'System Reliability', group: 'Systems and operating profiles', description: 'Combine installed Part models in a series, parallel or K-of-N system.', aliases: 'RBD fault tree reliability block diagram', system: true},
  {id: 'system_allocation', name: 'Reliability Allocation', group: 'Systems and operating profiles', description: 'Allocate a system reliability target among installed Parts.', aliases: 'ARINC FOO requirements targets', system: true},
  {id: 'system_comparison', name: 'Design Comparison', group: 'Systems and operating profiles', description: 'Compare two to four saved system designs.', aliases: 'baseline alternatives system', system: true},
  {id: 'mission', name: 'Mission Profiles', group: 'Systems and operating profiles', description: 'Evaluate models over operating phases, stresses and durations.', aliases: 'duty cycle environment operating profile'},
  {id: 'repairable', name: 'Repairable Systems', group: 'Field performance and service', description: 'Analyze failure-event histories and repairable-system trends.', aliases: 'MTBF ROCOF Crow AMSAA Duane reliability growth'},
  {id: 'maintenance', name: 'Maintenance', group: 'Field performance and service', description: 'Evaluate replacement policies using failure models and service costs.', aliases: 'preventive replacement supportability service'},
  {id: 'stress_strength', name: 'Stress–Strength', group: 'Physical failure', description: 'Compare load and strength distributions to estimate failure probability.', aliases: 'interference overlap load strength'},
  {id: 'physics', name: 'Stress–Life Fatigue', group: 'Physical failure', description: 'Evaluate fatigue life using stress cycles, material data and load spectra.', aliases: 'SN S-N Basquin Miner vibration'},
  {id: 'physics_strain', name: 'Strain–Life Fatigue', group: 'Physical failure', description: 'Evaluate fatigue from strain cycles and material properties.', aliases: 'Coffin Manson low cycle strain'},
  {id: 'physics_crack', name: 'Crack Growth', group: 'Physical failure', description: 'Estimate crack propagation using geometry, loading and material properties.', aliases: 'Paris fracture damage tolerance'},
  {id: 'physics_mechanism', name: 'Acceleration Models', group: 'Physical failure', description: 'Specify or fit physical acceleration mechanisms and compare conditions.', aliases: 'Arrhenius Eyring Hallberg Peck Black Norris Landzberg'},
];

export function methodName(id: string): string {
  return analysisMethods.find(method => method.id === (id === 'alt_dual' ? 'alt' : id))?.name || id;
}
