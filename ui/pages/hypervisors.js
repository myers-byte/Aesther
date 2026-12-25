import { page, api, h, go, part, facts, state, table, empty, press, sure, askFor, form, notice, can, plain, mib, size, when } from '../core.js';

const KINDS = { 'qemu-vmfleet': ['QEMU and KVM', 'machines'], 'libvirt-observer': ['libvirt', 'libvirt'], kubevirt: ['KubeVirt', 'kubernetes'], 'cloud-hypervisor': ['Cloud Hypervisor', 'cloud-hypervisor'], firecracker: ['Firecracker', 'firecracker'] };
const checks = found => h('ul', { class: 'stack', style: 'gap:.3rem' }, Object.entries(found).map(([name, ok]) => h('li', {}, state(ok ? 'present' : 'missing', ok ? 'run' : 'bad'), ` ${{ binary: 'its program', kvm: 'the processor’s support (KVM)', kernel: 'a Linux kernel to start', rootfs: 'a disk with a system' }[name] || plain(name)}`)));
const sizes = { memory_mib: { title: 'Memory, MiB', kind: 'number', value: 512, low: 128, high: 65536 }, cpus: { title: 'Processors', kind: 'number', value: 1, low: 1, high: 32 } };

page('hypervisors', { group: 'Hypervisors', title: 'Every hypervisor', about: 'What can run machines on this computer, and which one suits which work.', words: 'inventory backend realm fabric plan container microvm wasm kata gvisor' }, async view => {
  view.add(h('div', { class: 'stack wide' }, view.live(() => api('hypervisors'), ({ backends }) => table([['Name', one => { const [name, where] = KINDS[one.id] || [plain(one.id), null]; return where ? h('a', { href: '#/' + where }, name) : name; }], ['State', one => state(one.available ? 'ready' : 'not here')], ['Machines', one => one.instances.length, 'num'], ['It can', one => one.capabilities.map(plain).join(', ')], ['Why not', one => one.reason]], backends), 10),
    part('Which would AETHER choose?', h('p', { class: 'soft', style: 'margin-bottom:.75rem' }, 'For each degree of isolation, from what is installed here. This only advises.'), view.live(() => api('realm-fabric', undefined, { partial: true }), one => (one.plans ? table([['Isolation', ([name]) => plain(name)], ['Choice', ([, plan]) => plan.backend || 'None'], ['Because', ([, plan]) => plan.reason]], Object.entries(one.plans)) : empty(one.reason || 'It cannot be told now.')), 15))));
});

page('kvm', { group: 'Hypervisors', title: 'QEMU and KVM', about: 'The engine behind Machines. With KVM, code runs directly on the processor.', words: 'virtual machine accelerator emulation tcg aetheros default preflight' }, async view => {
  view.actions.append(go('Machines', 'machines', 'main'));
  const box = view.live(async () => ({ ready: await api('preflight'), vm: await api('vm'), saved: await api('vm/snapshots') }), ({ ready, vm, saved }) => {
    const start = (label, action, look) => press(label, async () => { await api('vm/' + action, { memory_mib: 2048, cpus: 2 }); box.again(); }, look);
    return h('div', { class: 'halves' }, part('This computer', facts({ KVM: state(ready.kvm_available ? 'present' : 'missing', ready.kvm_available ? 'run' : 'wait'), 'Without it': 'Machines are emulated, about ten times slower', QEMU: ready.qemu, Firmware: ready.firmware_ready, 'Machines are': ready.guest_arch }), !ready.kvm_available && h('p', { class: 'soft small', style: 'margin-top:.6rem' }, 'On a Linux computer, turn on virtualisation in the firmware and let AETHER use /dev/kvm. Phones and most rented servers do not offer it.')),
      part('AetherOS', h('p', { class: 'soft', style: 'margin-bottom:.75rem' }, 'AETHER’s own small Linux, in the machine called default.'), facts({ State: state(vm.status), 'Its image': ready.aetheros_ready ? 'here' : 'not built or downloaded here' }), can('operator') && h('div', { class: 'row', style: 'margin-top:1rem' }, vm.status === 'stopped' ? [ready.aetheros_ready && start('Start AetherOS', 'start-aetheros', 'main'), ready.disk_exists && start('Start its disk', 'start'), !ready.disk_exists && press('Make it a disk', async () => { await api('vm/disk', { size_gib: 16 }); box.again(); })] : [go('Open its console', 'machines/default', 'main'), press('Stop it', async () => { await api('vm/stop', {}); box.again(); })])),
      saved.snapshots.length > 0 && part('Snapshots inside its disk', table([['Name', one => one.name || one], ['', one => can('operator') && press('Go back', async () => { const name = one.name || one; if (await sure(`Go back to ${name}?`, 'What came after it is lost.', 'Go back')) await api('vm/restore', { name, confirmation: 'RESTORE:' + name }); }), 'acts']], saved.snapshots)));
  }, 4);
  view.add(box);
});

page('firecracker', { group: 'Hypervisors', title: 'Firecracker', about: 'Very small machines that start in a fraction of a second. Needs KVM.', words: 'microvm serverless snapshot aws' }, async view => {
  const box = view.live(() => api('firecracker'), one => {
    const act = (label, action, look = '', body = {}) => press(label, async () => { await api('firecracker/' + action, body); box.again(); }, look);
    return h('div', { class: 'halves' }, part('Now', facts({ State: state(one.status), Memory: one.memory_mib && mib(one.memory_mib), Processors: one.cpus }), one.preflight.available ? can('operator') && h('div', { class: 'row', style: 'margin-top:1rem' }, one.status === 'stopped' ? press('Start', () => askFor('Start a small machine', sizes, 'Start', async values => { await api('firecracker/start', values); box.again(); }), 'main') : [one.status === 'paused' ? act('Go on', 'resume', 'main') : act('Pause', 'pause'), press('Save it', () => askFor('Save it', { name: { title: 'Name', need: true } }, 'Save', async values => { await api('firecracker/snapshot', values); box.again(); })), act('Stop', 'stop')]) : [h('p', { style: 'margin:1rem 0 .5rem' }, 'It cannot start here yet. It needs:'), checks(one.preflight.checks), h('p', { class: 'soft small', style: 'margin-top:.6rem' }, 'docs/VIRTUAL-MACHINE.md says how to get each.')]),
      part('Saved', table([['Name', name => name], ['', name => can('operator') && press('Go back to it', async () => { await api('firecracker/restore', { name, confirmation: 'RESTORE:' + name }); box.again(); }), 'acts']], one.snapshots, 'Nothing is saved.')));
  }, 4);
  view.add(box);
});

page('cloud-hypervisor', { group: 'Hypervisors', title: 'Cloud Hypervisor', about: 'A modern hypervisor in Rust for server machines. Needs KVM.', words: 'rust intel server' }, async view => {
  const box = view.live(async () => ({ one: await api('cloud-hypervisor'), ready: await api('cloud-hypervisor/preflight') }), ({ one, ready }) => {
    const act = (label, action, look = '') => press(label, async () => { await api('cloud-hypervisor/' + action, {}); box.again(); }, look);
    return h('div', { class: 'halves' }, part('Now', facts({ State: state(one.status), Memory: one.memory_mib && mib(one.memory_mib), Processors: one.cpus }), can('operator') && ready.ready && h('div', { class: 'row', style: 'margin-top:1rem' }, one.status === 'stopped' ? press('Start', () => askFor('Start a machine', sizes, 'Start', async values => { await api('cloud-hypervisor/start', values); box.again(); }), 'main') : [one.status === 'paused' ? act('Go on', 'resume', 'main') : act('Pause', 'pause'), act('Stop', 'stop')], act('Check that it is as noted', 'reconcile'))),
      part('What it needs', checks(ready.checks), !ready.ready && h('p', { class: 'soft small', style: 'margin-top:.6rem' }, ready.reason)));
  }, 4);
  view.add(box);
});

page('libvirt', { group: 'Hypervisors', title: 'libvirt', about: 'Machines that virt-manager and other tools made. AETHER shows them and leaves them alone.', words: 'virsh virt-manager domain' }, async view => {
  view.add(view.live(() => api('libvirt'), one => (one.available ? table([['Name', domain => domain.name], ['State', domain => state(domain.state)], ['Id', domain => domain.uuid || domain.id]], one.domains, 'libvirt knows no machines.') : empty(`Not here: ${one.reason}. The address is ${one.uri}.`, can('admin') && go('Change the address', 'settings'))), 8));
});

page('kubernetes', { group: 'Hypervisors', title: 'Kubernetes', about: 'Machines as cluster objects, through AETHER’s operator or KubeVirt.', words: 'k8s k3s kubevirt operator crd cluster helm pod migrate live migration' }, async view => {
  const text = 'kubectl apply -k k8s/operator\n\napiVersion: aether.myers-byte.github.io/v1alpha1\nkind: Machine\nmetadata:\n  name: web\n  namespace: aether-system\nspec:\n  os: debian\n  memoryMib: 2048\n  packages: [nginx]';
  view.add(h('div', { class: 'halves' }, part('AETHER’s operator', h('p', { class: 'soft', style: 'margin-bottom:.75rem' }, 'Machines, networks, secrets and checkpoints are ordinary objects. The cluster itself refuses what is too large, and a second copy of the operator takes over if the first stops.'), h('pre', { class: 'output' }, text)),
    part('KubeVirt', view.live(() => api('kubevirt'), one => (one.configured ? [facts({ State: state(one.available ? 'ready' : 'not reachable'), Machine: one.name || one.vm, Phase: one.phase, Node: one.node }), can('operator') && h('div', { class: 'row', style: 'margin-top:1rem' }, ['start', 'stop'].map(action => press(action === 'start' ? 'Start' : 'Stop', () => api('kubevirt/' + action, {}))), one.migration_enabled && press('Move it to another node', () => api('kubevirt/migrate', {})), !one.migration_enabled && h('p', { class: 'soft small' }, 'Moving between nodes needs two nodes with KVM and shared storage.'))] : empty(`This AETHER does not run inside a cluster: ${one.reason}. docs/KUBEVIRT.md has the steps.`)), 8))));
});
