import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { DRACOLoader } from 'three/examples/jsm/loaders/DRACOLoader.js';
import * as SkeletonUtils from 'three/examples/jsm/utils/SkeletonUtils.js';

// Cache loaded GLTF records { scene, animations } to avoid redundant downloads
const MODEL_CACHE = new Map();
const gltfLoader = new GLTFLoader();

// Attach Draco decoder only when running in a browser environment (GLTFLoader
// invokes it exclusively if a GLB actually uses KHR_draco_mesh_compression).
try {
  if (typeof window !== 'undefined') {
    const dracoLoader = new DRACOLoader();
    dracoLoader.setDecoderPath('/draco/');
    gltfLoader.setDRACOLoader(dracoLoader);
  }
} catch {
  // Ignore Draco setup issues in headless Node unit-test environments
}

/**
 * Loads a raw GLB/GLTF scene + animations for rigged Digital Humans (patients/staff).
 * Supports both static URLs (`/models/patients/...glb`) and ephemeral `blob:` URLs
 * created from local file drops (`URL.createObjectURL(file)`).
 *
 * Uses `SkeletonUtils.clone` when cloning cached skinned meshes so skeletal bindings
 * remain intact across multiple instances.
 */
export function clearModelCache() {
  MODEL_CACHE.clear();
}

export async function loadRawGlb(url, { bypassCache = false, timeoutMs = 12000 } = {}) {
  if (!url || typeof url !== 'string') return null;

  const isEphemeral = url.startsWith('blob:') || url.startsWith('data:');
  const isRemote = !isEphemeral && (url.startsWith('http://') || url.startsWith('https://') || url.startsWith('/'));
  if (isRemote && typeof navigator !== 'undefined' && navigator.onLine === false) {
    throw new Error(`Offline: cannot fetch external GLB asset "${url}"; falling back to procedural anatomical rig.`);
  }

  let record = !bypassCache && !isEphemeral ? MODEL_CACHE.get(url) : null;

  if (!record) {
    const gltf = await new Promise((resolve, reject) => {
      let settled = false;
      const timer = timeoutMs > 0
        ? setTimeout(() => {
            if (!settled) {
              settled = true;
              reject(new Error(`Timed out after ${timeoutMs}ms loading GLB "${url}"; falling back to procedural rig.`));
            }
          }, timeoutMs)
        : null;

      gltfLoader.load(
        url,
        (res) => {
          if (settled) return;
          settled = true;
          if (timer) clearTimeout(timer);
          resolve(res);
        },
        undefined,
        (err) => {
          if (settled) return;
          settled = true;
          if (timer) clearTimeout(timer);
          reject(err instanceof Error ? err : new Error(String(err?.message || err || 'GLB load failed')));
        }
      );
    });
    record = {
      scene: gltf.scene,
      animations: Array.isArray(gltf.animations) ? gltf.animations : [],
    };
    if (!isEphemeral) {
      MODEL_CACHE.set(url, record);
    }
  }

  const clonedScene = isEphemeral ? record.scene : SkeletonUtils.clone(record.scene);

  clonedScene.traverse((node) => {
    if (node.isMesh || node.isSkinnedMesh) {
      node.castShadow = true;
      node.receiveShadow = true;
      if (node.isSkinnedMesh) {
        // Prevent false frustum culling after skeletal retargeting onto the hospital bed
        node.frustumCulled = false;
      }
      const mats = Array.isArray(node.material) ? node.material : [node.material];
      for (const m of mats) {
        if (!m) continue;
        // Keep subtle realistic skin/fabric PBR sheen without plastic glare
        if (typeof m.envMapIntensity === 'number') {
          m.envMapIntensity = Math.min(m.envMapIntensity, 0.85);
        }
      }
    }
  });

  return {
    scene: clonedScene,
    animations: record.animations,
  };
}

/**
 * Loads a GLTF / GLB model and parses interaction metadata according to the
 * Bestie 3D Asset Production Specification.
 *
 * Automatically binds:
 * - INTERACT_* -> interactables list with pointer raycasting
 * - SCREEN_*   -> displays designated for dynamic canvas textures
 * - MOVE_*     -> articulated sub-components (backrests, levers)
 * - SOCKET_*   -> mounting points for accessories
 */
export async function loadHospitalAsset(url, {
  position = [0, 0, 0],
  rotation = [0, 0, 0],
  scale = [1, 1, 1],
  interactables = [],
  fallbackBuilder = null,
} = {}) {
  try {
    const loaded = await loadRawGlb(url);
    if (!loaded || !loaded.scene) {
      throw new Error(`Empty GLB scene returned for ${url}`);
    }
    const gltf = loaded.scene;

    gltf.position.set(...position);
    gltf.rotation.set(...rotation);
    gltf.scale.set(...scale);

    const screens = {};
    const sockets = {};
    const movingParts = {};

    gltf.traverse((node) => {
      if (node.isMesh) {
        node.castShadow = true;
        node.receiveShadow = true;

        const name = node.name || '';
        if (name.startsWith('INTERACT_')) {
          const actionKey = name.replace('INTERACT_', '').toLowerCase().replace(/_/g, ':');
          node.userData = { action: actionKey, label: node.name };
          interactables.push(node);
        } else if (name.startsWith('SCREEN_')) {
          const screenKey = name.replace('SCREEN_', '').toLowerCase();
          screens[screenKey] = node;
        } else if (name.startsWith('MOVE_')) {
          const moveKey = name.replace('MOVE_', '').toLowerCase();
          movingParts[moveKey] = node;
        }
      } else if (node.name && node.name.startsWith('SOCKET_')) {
        const socketKey = node.name.replace('SOCKET_', '').toLowerCase();
        sockets[socketKey] = node;
      }
    });

    return {
      group: gltf,
      scene: gltf,
      animations: loaded.animations,
      isProcedural: false,
      screens,
      sockets,
      movingParts,
    };
  } catch (err) {
    console.warn(`[AssetLoader] Could not load GLB from ${url}. Falling back to procedural asset.`, err);
    if (typeof fallbackBuilder === 'function') {
      const fallback = fallbackBuilder();
      if (!fallback) return null;
      return {
        group: fallback.group || fallback,
        isProcedural: true,
        ...fallback,
      };
    }
    return null;
  }
}
