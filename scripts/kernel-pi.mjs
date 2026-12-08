// Copy the kernel Pi runtime into a release bundle.
//
// The server resolves `pi-kernel/pi-home/bin/pi` by walking the ancestors of its
// own executable (`crates/server/src/agent_runtime/binaries.rs`), so the bundle
// only has to place it where that walk reaches it. Everything here is about
// making the copy small and self-contained:
//
// - only the release `install/current-version` points at (not the whole
//   `releases/` history, not the build scratch dir),
// - the `bin/` launcher and `node-path`,
// - and, when `node-path` points inside `pi-home`, the Node runtime itself, with
//   the recorded path rewritten to the relative form the launcher resolves
//   against the kernel home.
//
// A bundle without a kernel runtime runs nothing (the server answers
// `runtime.kernel_missing`), so a missing `pi-home` is an error unless
// `MUTEKI_ALLOW_MISSING_KERNEL_PI=1` says this build is deliberately unprovisioned.
import { cp, mkdir, readFile, readdir, stat, writeFile } from 'node:fs/promises';
import path from 'node:path';

async function exists(file) {
  return stat(file).then(() => true, () => false);
}

async function treeBytes(dir) {
  let total = 0;
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    total += entry.isDirectory() ? await treeBytes(full) : (await stat(full)).size;
  }
  return total;
}

/** Copy `<root>/pi-kernel/pi-home` into `<bundle>/pi-kernel/pi-home`. */
export async function copyKernelPi(root, bundle) {
  const home = path.join(root, 'pi-kernel', 'pi-home');
  const currentFile = path.join(home, 'install', 'current-version');
  if (!(await exists(currentFile))) {
    if (process.env.MUTEKI_ALLOW_MISSING_KERNEL_PI === '1') {
      console.warn('[kernel-pi] pi-home is not provisioned; the bundle will have no Pi runtime');
      return null;
    }
    throw new Error(
      `Kernel Pi runtime is not provisioned (${path.relative(root, home)}). ` +
      'Run pi-kernel/scripts/pi-vendor.sh and pi-kernel/scripts/pi-build.sh first, ' +
      'or set MUTEKI_ALLOW_MISSING_KERNEL_PI=1 for a deliberately unprovisioned build.',
    );
  }
  const version = (await readFile(currentFile, 'utf8')).trim();
  if (!version) throw new Error(`${currentFile} is empty`);
  const release = path.join(home, 'install', 'releases', version);
  if (!(await exists(path.join(release, 'node_modules', '.bin', 'pi')))) {
    throw new Error(`Kernel Pi release ${version} is incomplete: ${path.relative(root, release)}`);
  }

  const dest = path.join(bundle, 'pi-kernel', 'pi-home');
  await cp(path.join(home, 'bin'), path.join(dest, 'bin'), { recursive: true, dereference: true });
  await mkdir(path.join(dest, 'install'), { recursive: true });
  await cp(currentFile, path.join(dest, 'install', 'current-version'));
  await cp(release, path.join(dest, 'install', 'releases', version), { recursive: true, dereference: true });
  // Pi is MIT-licensed third-party code; its license travels with the runtime.
  const license = path.join(root, 'vendor', 'upstream-pi', 'LICENSE');
  if (await exists(license)) await cp(license, path.join(dest, 'LICENSE.pi'));

  let nodePath = null;
  if (await exists(path.join(home, 'node-path'))) {
    nodePath = (await readFile(path.join(home, 'node-path'), 'utf8')).trim();
  }
  if (nodePath) {
    const absolute = path.isAbsolute(nodePath) ? nodePath : path.resolve(home, nodePath);
    const inside = path.relative(home, absolute);
    const travels = inside && !inside.startsWith('..') && !path.isAbsolute(inside);
    if (travels && (await exists(absolute))) {
      await cp(absolute, path.join(dest, inside), { recursive: true, dereference: true });
      await writeFile(path.join(dest, 'node-path'), `${inside}\n`);
    } else {
      await writeFile(path.join(dest, 'node-path'), `${nodePath}\n`);
      console.warn(
        `[kernel-pi] node-path (${nodePath}) is outside the kernel home; the target must provide node >= 22.19 ` +
        '(see pi-kernel/scripts/pi-node.sh --use)',
      );
    }
  } else {
    console.warn('[kernel-pi] node-path is not recorded; the target must provide node >= 22.19 on PATH');
  }

  return { version, bytes: await treeBytes(dest) };
}
