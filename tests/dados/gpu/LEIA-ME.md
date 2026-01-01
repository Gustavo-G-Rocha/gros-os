# Saídas de exemplo para os testes de `gros hw gpu` (tests/test_hw.py)

| Pasta | Origem |
|---|---|
| `virtualbox-svga/` | **capturada** na forja (VirtualBox, controladora VMSVGA sem 3D): `lspci -nnk` e `eglinfo -B` de um chroot Ubuntu 26.04 com Mesa 26.0.8, em 22/11/2026. Exceção: `glxinfo-3d.txt` (VMSVGA com 3D ligado) é **montada** |
| `llvmpipe/` | **capturada** no mesmo chroot: `xvfb-run glxinfo -B` e `LIBGL_ALWAYS_SOFTWARE=1 eglinfo -B` |
| `gtx1650-nvidia/`, `gtx1650-nouveau/`, `uhd630/`, `hd4000/`, `pc-a-hibrido/` | **montadas** no formato real acima (mesmos campos e ordem do mesa-utils 9.0 e do lspci), com os ids PCI e nomes reais das placas. Trocar pelas capturas de verdade na Fase 8a (`lspci -nnk`, `glxinfo -B`, `eglinfo -B` no PC A e no note B). |

Ids: GTX 1650 TU117 `10de:1f82` · UHD 630 do i5-10400 (CometLake-S GT2) `8086:9bc8` · HD 4000 de notebook (Ivy Bridge) `8086:0166`.
