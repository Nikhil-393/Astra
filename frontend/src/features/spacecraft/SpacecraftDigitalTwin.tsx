import { Component, Suspense, useEffect, useMemo, useState, type ReactNode } from "react";
import { Canvas } from "@react-three/fiber";
import { useThree, type ThreeEvent } from "@react-three/fiber";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import * as THREE from "three";
import type { SubsystemKey } from "../../types/mission";
import { statusColor, subsystemLabels, type SubsystemSnapshot } from "./subsystemState";

interface SpacecraftDigitalTwinProps {
  snapshots: Record<SubsystemKey, SubsystemSnapshot>;
  selected: SubsystemKey;
  onSelect: (subsystem: SubsystemKey) => void;
}

class SceneErrorBoundary extends Component<{ children: ReactNode; onError: () => void }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch() {
    this.props.onError();
  }

  render() {
    return this.state.failed ? null : this.props.children;
  }
}

function Selectable({
  subsystem,
  snapshot,
  selected,
  onSelect,
  children,
}: {
  subsystem: SubsystemKey;
  snapshot: SubsystemSnapshot;
  selected: boolean;
  onSelect: (subsystem: SubsystemKey) => void;
  children: ReactNode;
}) {
  const color = statusColor[snapshot.health];
  const handleClick = (event: ThreeEvent<MouseEvent>) => {
    event.stopPropagation();
    onSelect(subsystem);
  };
  return (
    <group onClick={handleClick}>
      {children}
      {selected && (
        <mesh>
          <sphereGeometry args={[0.045, 10, 8]} />
          <meshBasicMaterial color={color} />
        </mesh>
      )}
    </group>
  );
}

function PanelArray({
  side,
  snapshot,
  selected,
  onSelect,
}: {
  side: -1 | 1;
  snapshot: SubsystemSnapshot;
  selected: boolean;
  onSelect: (subsystem: SubsystemKey) => void;
}) {
  const color = statusColor[snapshot.health];
  const cells = useMemo(() => Array.from({ length: 5 }, (_, index) => index), []);
  return (
    <Selectable subsystem="POWER" snapshot={snapshot} selected={selected} onSelect={onSelect}>
      <group position={[side * 2.25, 0, 0]} rotation={[0, 0, side * -0.035]}>
        <mesh>
          <boxGeometry args={[2.05, 0.075, 1.18]} />
          <meshStandardMaterial color="#263b50" metalness={0.65} roughness={0.38} />
        </mesh>
        {cells.map((index) => (
          <mesh key={index} position={[-0.82 + index * 0.41, 0.043, 0]}>
            <boxGeometry args={[0.36, 0.018, 1.02]} />
            <meshStandardMaterial
              color={snapshot.health === "OFFLINE" || snapshot.health === "UNAVAILABLE" ? "#344456" : "#25536d"}
              emissive={color}
              emissiveIntensity={selected ? 0.16 : 0.035}
              metalness={0.42}
              roughness={0.52}
            />
          </mesh>
        ))}
        <mesh position={[0, 0.055, 0]}>
          <boxGeometry args={[2.02, 0.012, 0.025]} />
          <meshBasicMaterial color={color} />
        </mesh>
      </group>
    </Selectable>
  );
}

function Antenna({ snapshot, selected, onSelect }: {
  snapshot: SubsystemSnapshot;
  selected: boolean;
  onSelect: (subsystem: SubsystemKey) => void;
}) {
  const color = statusColor[snapshot.health];
  return (
    <Selectable subsystem="COMMUNICATION" snapshot={snapshot} selected={selected} onSelect={onSelect}>
      <group position={[0.78, 0.7, 0.05]}>
        <mesh position={[0, 0.34, 0]}>
          <cylinderGeometry args={[0.025, 0.035, 0.68, 8]} />
          <meshStandardMaterial color="#8fa3b3" metalness={0.75} roughness={0.3} />
        </mesh>
        <mesh position={[0.1, 0.69, 0]} rotation={[0.25, 0, -0.48]}>
          <sphereGeometry args={[0.3, 24, 12, 0, Math.PI * 2, 0, Math.PI / 2]} />
          <meshStandardMaterial color="#9bafbf" side={THREE.DoubleSide} metalness={0.72} roughness={0.3} />
        </mesh>
        <mesh position={[0.1, 0.69, 0]} rotation={[0.25, 0, -0.48]}>
          <torusGeometry args={[0.3, 0.012, 5, 28, Math.PI]} />
          <meshBasicMaterial color={color} />
        </mesh>
        <mesh position={[0.1, 0.7, 0.02]}>
          <sphereGeometry args={[0.045, 10, 8]} />
          <meshBasicMaterial color={color} />
        </mesh>
      </group>
    </Selectable>
  );
}

function SpacecraftModel({ snapshots, selected, onSelect }: SpacecraftDigitalTwinProps) {
  const radiatorColor = statusColor[snapshots.THERMAL.health];
  const propulsionColor = statusColor[snapshots.PROPULSION.health];
  return (
    <group rotation={[0.08, -0.22, 0]}>
      <PanelArray side={-1} snapshot={snapshots.POWER} selected={selected === "POWER"} onSelect={onSelect} />
      <PanelArray side={1} snapshot={snapshots.POWER} selected={selected === "POWER"} onSelect={onSelect} />
      <Selectable subsystem="THERMAL" snapshot={snapshots.THERMAL} selected={selected === "THERMAL"} onSelect={onSelect}>
        <group position={[0, -0.47, 0.57]} rotation={[0, 0, 0]}>
          <mesh>
            <boxGeometry args={[1.3, 0.035, 0.68]} />
            <meshStandardMaterial color="#364653" metalness={0.65} roughness={0.42} />
          </mesh>
          {Array.from({ length: 7 }, (_, index) => (
            <mesh key={index} position={[-0.53 + index * 0.175, 0.03, 0]}>
              <boxGeometry args={[0.045, 0.02, 0.57]} />
              <meshStandardMaterial color="#687b84" emissive={radiatorColor} emissiveIntensity={selected === "THERMAL" ? 0.18 : 0.04} />
            </mesh>
          ))}
          <mesh position={[0, 0.048, 0]}>
            <boxGeometry args={[1.3, 0.012, 0.02]} />
            <meshBasicMaterial color={radiatorColor} />
          </mesh>
        </group>
      </Selectable>
      <Selectable subsystem="PROPULSION" snapshot={snapshots.PROPULSION} selected={selected === "PROPULSION"} onSelect={onSelect}>
        <group position={[0, 0, -1.05]}>
          <mesh rotation={[Math.PI / 2, 0, 0]}>
            <cylinderGeometry args={[0.17, 0.32, 0.65, 20]} />
            <meshStandardMaterial color="#526373" metalness={0.62} roughness={0.36} />
          </mesh>
          <mesh position={[0, 0, -0.35]} rotation={[Math.PI / 2, 0, 0]}>
            <cylinderGeometry args={[0.11, 0.19, 0.11, 20]} />
            <meshStandardMaterial color={propulsionColor} emissive={propulsionColor} emissiveIntensity={selected === "PROPULSION" ? 0.24 : 0.04} />
          </mesh>
          <mesh position={[0, 0, -0.45]} rotation={[Math.PI / 2, 0, 0]}>
            <ringGeometry args={[0.1, 0.16, 20]} />
            <meshBasicMaterial color={propulsionColor} side={THREE.DoubleSide} />
          </mesh>
        </group>
      </Selectable>
      <Antenna snapshot={snapshots.COMMUNICATION} selected={selected === "COMMUNICATION"} onSelect={onSelect} />
      <mesh>
        <boxGeometry args={[1.12, 0.72, 1.62]} />
        <meshStandardMaterial color="#30445a" metalness={0.62} roughness={0.38} />
      </mesh>
      <mesh position={[0, 0.38, 0]}>
        <boxGeometry args={[0.74, 0.08, 0.98]} />
        <meshStandardMaterial color="#50677d" metalness={0.65} roughness={0.32} />
      </mesh>
      <mesh position={[0, 0.045, 0.82]}>
        <boxGeometry args={[0.62, 0.28, 0.04]} />
        <meshStandardMaterial color="#243b51" metalness={0.5} roughness={0.35} />
      </mesh>
      <mesh position={[0, 0.05, 0.85]}>
        <circleGeometry args={[0.09, 24]} />
        <meshBasicMaterial color="#69bdcb" />
      </mesh>
      <mesh position={[0, -0.52, -0.1]}>
        <cylinderGeometry args={[0.065, 0.065, 0.7, 8]} />
        <meshStandardMaterial color="#8295a3" metalness={0.72} roughness={0.3} />
      </mesh>
    </group>
  );
}

function OrbitControlsController() {
  const { camera, gl, invalidate, size } = useThree();
  useEffect(() => {
    const aspectRatio = size.width / Math.max(1, size.height);
    const distance = Math.max(8.5, 8.6 / Math.max(0.55, Math.min(aspectRatio, 1)));
    camera.position.set(distance * 0.55, distance * 0.34, distance * 0.73);
    const controls = new OrbitControls(camera, gl.domElement);
    controls.enableDamping = false;
    controls.minDistance = 4.2;
    controls.maxDistance = 18;
    controls.maxPolarAngle = Math.PI * 0.84;
    controls.target.set(0, 0, 0);
    const requestFrame = () => invalidate();
    controls.addEventListener("change", requestFrame);
    controls.update();
    return () => {
      controls.removeEventListener("change", requestFrame);
      controls.dispose();
    };
  }, [camera, gl, invalidate, size.width, size.height]);
  return null;
}

export function SpacecraftDigitalTwin(props: SpacecraftDigitalTwinProps) {
  const [webglFailed, setWebglFailed] = useState(false);
  const selectedSnapshot = props.snapshots[props.selected];
  if (webglFailed) {
    return (
      <div className="grid min-h-[360px] place-items-center rounded-lg border border-line bg-[#091522] p-6 text-center">
        <div>
          <p className="text-sm font-medium text-slate-200">3D rendering is unavailable</p>
          <p className="mt-2 max-w-md text-xs leading-5 text-muted">
            WebGL could not be initialized in this browser. Live subsystem status and telemetry remain available in the mission panels.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="relative h-[360px] overflow-hidden rounded-lg border border-line bg-[#071321] sm:h-[470px]">
      <div className="absolute left-3 top-3 z-10 rounded border border-line bg-[#0a1725]/90 px-2.5 py-2">
        <p className="eyebrow">PROCEDURAL DIGITAL TWIN</p>
        <p className="mt-1 text-[9px] text-slate-500">Orbit · drag to rotate · scroll to zoom</p>
      </div>
      <div className="absolute right-3 top-3 z-10 max-w-[190px] rounded border border-line bg-[#0a1725]/90 px-2.5 py-2 text-right">
        <p className="eyebrow">{props.selected.replace(/_/g, " ")}</p>
        <p className="mt-1 text-[10px]" style={{ color: statusColor[selectedSnapshot.health] }}>
          {selectedSnapshot.health.replace(/_/g, " ")}
        </p>
      </div>
      <SceneErrorBoundary onError={() => setWebglFailed(true)}>
        <Canvas
          className="!absolute inset-0 h-full w-full"
          frameloop="demand"
          dpr={[1, 1.5]}
          camera={{ position: [5.2, 3.4, 6.7], fov: 40 }}
          gl={{ antialias: true, powerPreference: "low-power", alpha: false }}
          onCreated={({ gl }) => {
            gl.setClearColor("#071321", 1);
          }}
        >
          <ambientLight intensity={1.1} />
          <directionalLight position={[4, 6, 5]} intensity={2} />
          <directionalLight position={[-4, -2, -4]} intensity={0.55} color="#7ab8c7" />
          <Suspense fallback={null}>
            <SpacecraftModel {...props} />
          </Suspense>
          <OrbitControlsController />
        </Canvas>
      </SceneErrorBoundary>
      <div className="pointer-events-none absolute bottom-3 left-3 z-10 flex flex-wrap gap-1.5">
        {Object.entries(props.snapshots).map(([subsystem, snapshot]) => (
          <span key={subsystem} className="rounded border border-line bg-[#0a1725]/90 px-2 py-1 text-[8px] tracking-wide text-slate-300">
            <span className="mr-1.5 inline-block h-1.5 w-1.5 rounded-full" style={{ backgroundColor: statusColor[snapshot.health] }} />
            {subsystemLabels[subsystem as SubsystemKey]}
          </span>
        ))}
      </div>
      <div className="sr-only">
        Interactive 3D spacecraft components: {Object.values(subsystemLabels).join(", ")}.
      </div>
      {webglFailed && <div role="alert" className="sr-only">WebGL initialization failed.</div>}
    </div>
  );
}
