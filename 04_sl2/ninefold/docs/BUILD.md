# 构建

## 工具链

- coreclr 9.0（`DOTNET_ROOT` 指向 `<toolchain>/9.0`）
- 资源打包：`tools/pck/pcktool.py`（只读解包，重打用引擎侧工具）
- 目标平台：Linux x86_64

## 步骤

```sh
make deps     # 还原依赖
make core     # 玩法核心层
make sim      # 宿主层
make dist     # 装配发行包
```

`make dist` 只做两件事：把宿主 DLL 拷进 `dist/ninefold/mods/ninefold.sim/`，重建与安装目录的硬链接（不复制资源）。

## 产物

`dist/ninefold/`：

```
ninefold                     入口
ninefold.npk                 资源包
data_sts2_linuxbsd_x86_64/   核心程序集
mods/ninefold.sim/           宿主
userdata.default/            出厂用户目录
```

## 冒烟

```sh
cd dist/ninefold && ./run-headless.sh &
python3 tools/rpc.py 8770 state   # 需先 cd dist/ninefold
```

`state.inRun` 为真即装配成功。完整回归用 `tools/flowtest.py`（同样在 `dist/ninefold` 下跑）。

## 注意

- 资源包与安装目录用硬链接，移动目录后跑 `tools/relink.sh`。
- 改宿主必须同时更新 `mods/ninefold.sim/` 里的 DLL，否则跑的是旧逻辑。
- `userdata/` 属于运行期数据，不进版本控制。
