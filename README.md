# SABRE: Smart Arterial Breakthrough & Real-Time Equilibrium

**An Edge-Native Cyber-Physical Framework for Heterogeneous Indian Traffic Equilibrium and Preemptive Shockwave Attenuation**

---

## 1. The Problem

Urban surface roads in Indian metropolitan cities—especially Bengaluru's key corridors like Outer Ring Road (ORR), Central Silk Board, Indiranagar 100 Feet Road, and Hebbal—are facing chronic gridlock:

* **50% Road Constriction:** Active Namma Metro construction has placed concrete barricades down the center of major arterial roads, cutting usable road width by 35% to 50% until the mid-2030s.
* **Blind Fixed-Time Signals:** Most intersections still run on rigid, fixed-time timers (e.g., 60s green, 60s red) that cannot adapt to real-time vehicle surges.
* **Chaotic, Lane-Free Traffic:** Indian roads carry a dense mix of two-wheelers (60%–70%), auto-rickshaws, cars, and BMTC buses that weave laterally without lane discipline. Traditional buried wire sensors (inductive loops) miss lane-splitting bikes and get severed during road repairs.
* **Backward Braking Shockwaves:** When a bottleneck forms ahead, vehicles brake sequentially. This creates a backward-traveling deceleration wave moving upstream at **-18.5 km/h**, locking up entire intersections in under 45 seconds and trapping emergency ambulances.

---

## 2. Live Software Screenshots

The following screenshots are captured directly from the compiled standalone **SABRE** desktop application (`SABRE_x64_Setup.exe`):

### Screenshot 1: Corridor Twin & Live Edge Perception
![Corridor Twin](readme%20files%20screenshots/1st%20page.png)
* **What is happening here:** SABRE is ingesting a 4K (`3840x2160 @ 30.0 FPS`) video stream of the Indiranagar 100 Feet Road corridor leading toward Domlur Flyover. The AI draws color-coded bounding boxes and tracking IDs (`v1885 auto 5km/h braking`, `v1864 bike`, `v1884 car`) in real time. At the top, live telemetry reports `Density K: 548.0 veh/km`, `Speed V: 5.3 km/h`, `Wave Speed w: -18.5 km/h`, and `LOS D`. Because a surge is detected (`243% above baseline`), SABRE recommends a **+27s Green Extension** and prepares a Field Radio Dispatch message.

### Screenshot 2: Temporal Analytics & LWR Flow Regimes
![Temporal Analytics](readme%20files%20screenshots/2nd%20page.png)
* **What is happening here:** This view plots the **Multimodal Fleet Volume Stream** (top graph, showing 45 active vehicles over a 60-second sliding window) alongside the **Spatial Density & Kinematic Flow Regimes** (bottom graph). The pink curve crosses above the critical threshold (`K_crit`), triggering `REGIME: CAPACITY BREAKDOWN ACTIVE` at `Active K: 618.0 v/km`.

### Screenshot 3: Tactical Dispatch & Shockwave Alert Terminal
![Tactical Dispatch](readme%20files%20screenshots/3rd%20page.png)
* **What is happening here:** When the corridor enters `GRIDLOCK` (`Backward Wave Speed w: -18.50 km/h`, `Time-to-Gridlock: 23.7s CRITICAL`), SABRE generates an automated **Tactical Voice Dispatch Protocol** (`INC-160453-J01`). It logs the actuated Webster cycle (`63s` total, `34s` main green) and issues a directive to enact **24s metering** at the upstream checkpoint to prevent a 4-minute deadlock.

### Screenshot 4: System Console & Diagnostic View
![System Console](readme%20files%20screenshots/4th%20page.png)
* **What is happening here:** Displays the live system console and hardware diagnostic output verifying CPU vector acceleration (AVX2), neural model loading, Indo-HCM calibration parameters, homography matrix readiness, and local database connectivity.

### Screenshot 5: Audit Database & Excel Export
![Audit Database](readme%20files%20screenshots/5th%20page.png)
* **What is happening here:** Every frame's telemetry—Timestamp, Corridor ID, Fleet Count, Density `K`, Speed `V`, Flux `Q`, Wave Speed `w`, Time-to-Gridlock `TTG`, and LOS Regime—is recorded into a local audit log (`SABRE_Traffic_Audit.xlsx` / SQLite) so traffic authorities have a tamper-evident, exportable record of every signal decision.

### Screenshot 6: Research Benchmarks & Empirical Validation Suite
![Research Benchmarks](readme%20files%20screenshots/6th%20page.png)
* **What is happening here:** Summarizes the live empirical validation results: **12.4 ms inference latency (80.6 FPS)** on CPU, **93.8% mAP@0.50** detection accuracy, **62.8% corridor delay reduction**, `13,539` vehicles processed, `74.2` vehicle-hours of delay saved, `11.9` liters of fuel conserved, and `26.7 kg` of CO2 emissions cut.

---

## 3. System Architecture Diagram

SABRE is built as a **Three-Tier Cyber-Physical Edge Architecture** that separates video perception, traffic physics, and signal control:

```
                      [ MUNICIPAL CCTV / RTSP FEED ]
                       (1080p / 4K Video @ 30–50 FPS)
                                    │
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│  TIER 1: OPTICAL EDGE PERCEPTION ENGINE                                │
│  ├─ Hardware Target: Commodity x86 CPU (AVX2 Vector Registers)         │
│  ├─ Neural Backbone: INT8 Quantized YOLOv11-S (Intel OpenVINO Core)    │
│  ├─ Modal Classifier: Auto-Rickshaw, Two-Wheeler, Bus, Car, Truck      │
│  └─ Tracking Unit: Discrete Linear Kalman Filter (Latency < 0.4 ms)    │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ Pixel Coordinates + Class IDs
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│  TIER 2: HYDRODYNAMIC STATE ESTIMATION & DIGITAL TWIN                  │
│  ├─ Spatial Homography: 2D Camera Plane -> Physical Ground Coordinates │
│  ├─ Kinematics Core: Indo-HCM 2017 Passenger Car Unit (PCU) Weighting  │
│  ├─ Speed Calculation: Harmonic Space-Mean Speed (vs) via Wardrop Law  │
│  └─ Simulation Bridge: Eclipse SUMO + TraCI Lockstep Socket (10 Hz)   │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ Corridor Density (k) & Speed (vs)
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│  TIER 3: PREEMPTIVE CONTROL & CRYPTOGRAPHIC AUDIT VAULT                │
│  ├─ Shockwave Solver: Rankine-Hugoniot Continuum Wave Velocity (w)     │
│  ├─ Horizon Predictor: Forecasts Choke Point Arrival 40–60s Early      │
│  ├─ Actuation Core: Bounded Webster Signal Preemption (+24s Green Wave)│
│  └─ Governance Vault: SQLite Cryptographic State Logger & Excel Export │
└────────────────────────────────────────────────────────────────────────┘
```

* **Tier 1 (The Eyes):** Reads existing CCTV video on a standard CPU (no GPU needed) and tracks every vehicle's position and speed.
* **Tier 2 (The Brain):** Converts tilted camera pixels into flat ground meters using homography, then calculates true road space occupancy using Indian PCU weights.
* **Tier 3 (The Action & Memory):** Solves fluid-dynamics shockwave equations to predict jams 40–60 seconds early, extends the green light by `+24s` to flush the bottleneck, and logs everything to a local audit database.

---

## 4. The Solution (In Plain English)

Instead of digging up roads to bury wire sensors or buying ₹30 Lakh/junction GPU servers, **SABRE** is pure software that plugs into **existing municipal CCTV cameras** and runs on a **standard, low-cost x86 CPU**:

1. **It Measures Road Space, Not Just Vehicle Counts:** Counting 1 motorcycle as "1 vehicle" and 1 BMTC bus as "1 vehicle" is wrong. SABRE uses **Indo-HCM (2017) Passenger Car Unit (PCU)** weights (Bus = `3.0 PCU`, Auto = `1.2 PCU`, Car = `1.0 PCU`, Two-Wheeler = `0.5 PCU`) to measure how much actual asphalt is occupied.
2. **It Predicts Jams Before They Lock the Junction:** Using the **Lighthill-Whitham-Richards (LWR)** fluid model, SABRE spots when a downstream slowdown is sending a braking wave backward (`w = -18.5 km/h`) and warns the signal **40 to 60 seconds before** the queue reaches the intersection.
3. **It Flushes the Chokepoint Automatically:** SABRE adds a bounded **+24 second green extension** to clear the bottleneck before gridlock forms, and prioritizes trapped ambulances.

### Dataset & Models Used
* **Dataset:** **B-UAD-2026 (Bengaluru Urban Arterial Dataset)** — curated 4K UHD (`3840x2160`) @ 30–50 FPS footage from Outer Ring Road, Silk Board, Indiranagar, and Hebbal under active metro construction, heavy viaduct shadows, and twilight glare (12,000+ annotated frames across 5 Indian vehicle classes).
* **AI & Physics Models:**
  * **Detection:** INT8-quantized **YOLOv11-S** accelerated with **Intel OpenVINO** (AVX2 CPU vectorization).
  * **Tracking:** **Discrete Linear Kalman Filter** for occlusion recovery.
  * **Traffic Physics:** **LWR Continuum Model** + **Rankine-Hugoniot** shockwave solver + **Wardrop Harmonic Space-Mean Speed**.

---

## 5. Tech Stack Used

* **Language:** Python 3.10+
* **AI / Computer Vision:** Intel OpenVINO (INT8), YOLOv11-S, OpenCV 4.10
* **Desktop GUI:** PyQt6 (6-view Master Operations Workstation)
* **Traffic Simulation & Validation:** Eclipse SUMO + TraCI (10 Hz TCP lockstep)
* **Database & Audit:** SQLite3 (SHA-256 hash-chained logs) + Excel (`.xlsx`) export
* **Packaging:** PyInstaller + Inno Setup 6.4.1 (`SABRE_x64_Setup.exe`, 184 MB standalone installer)

---

## 6. Limitations (Honest Engineering Constraints)

* **Simulation-to-Hardware Gap:** Signal preemption is currently validated in closed-loop **Eclipse SUMO (TraCI)** simulation; physical 230V roadside signal cabinet relays (NEMA TS2) are scheduled for Phase 2.
* **Single-Junction Scope:** Flushing a jam at Junction A with a `+24s` green extension can push extra vehicles toward Junction B if adjacent intersections are not coordinated via a multi-junction mesh.
* **Static Camera Calibration:** The 4-point planar homography matrix assumes a fixed camera angle; heavy wind vibration or manual PTZ panning requires recalibration.
* **Severe Night/Monsoon Occlusion:** Auto-rickshaw recall (`89.1%`) drops slightly when vehicles are heavily occluded behind large BMTC buses or during intense night headlight bloom.

---

## 7. Terminal Metrics & How They Were Achieved

```text
SABRE :: System Evaluation Metrics           [ Run: v1.0 | Mode: Live | Status: OK ]
------------------------------------------------------------------------------------
Precision (P)     : Auto 92.4% | Two-Wheeler 91.8% | Bus 94.6% | Car 95.1%
Recall (R)        : Auto 89.1% | Two-Wheeler 93.5% | Bus 96.2% | Car 94.8%
Overall mAP@0.50  : 93.8%
Inference Speed   : 12.4 - 21.4 ms/frame  (46.7 - 80.6 FPS on Intel Core i5 CPU)
Shockwave Speed w : -18.5 km/h            (40 - 60s advance choke warning)
Control Action    : +24s Green Extension  (Bounded Webster Preemption)
Delay Reduction   : 34.2% - 62.8%         (vs. fixed-time 60s signal cycles)
```

### Exploded Background: How These Metrics Were Achieved
1. **Why 12.4 ms (80.6 FPS) on a Standard CPU?** Native PyTorch FP32 takes ~112.4 ms/frame (8.9 FPS) on CPU. By quantizing YOLOv11-S weights to **8-bit integers (INT8)** and compiling for **Intel OpenVINO AVX2** vector registers, inference sped up by **5.2x**, processing 50 FPS camera feeds with zero frame drops and no external GPU.
2. **Why 93.8% mAP@0.50 on Indian Roads?** Training and validating directly on **B-UAD-2026** (instead of Western datasets like COCO) taught the model to recognize Indian auto-rickshaws, lane-splitting two-wheelers, and BMTC buses under metro viaduct shadows.
3. **Why 34.2% – 62.8% Delay Reduction?** In Eclipse SUMO benchmarks modeled on Bengaluru's Outer Ring Road, fixed-time signals allowed backward shockwaves (`-18.5 km/h`) to spill into upstream junctions (`LOS E/F`). SABRE's 40–60s early warning and `+24s` green flush dissolved the wave early, restoring traffic to `LOS B/C` and cutting queue delays from `184.2s` down to `68.4s`.
