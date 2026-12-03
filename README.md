# Service Grant Map

本地的虚构服务权限清单。程序解析一份 JSON 快照，列出服务及负责组，或查询一个服务从直接角色和角色引用取得的权限。程序不接触任何外部服务。

运行需 Python 3.10 或更新版本，仅用标准库。

```sh
python3 -m grantmap examples/grants.json services
python3 -m grantmap examples/grants.json effective notifier
```

`revision` 是这份清单的版本标记。服务记录有 `name`、`owner` 和角色数组；角色的 `includes` 指向其它角色，`permissions` 列出 `scope`、`operation`。作用域名称和操作均是字面标识，程序不会调用这些操作。两条角色路径带来同一个权限时，查询只输出一个权限，列出所有直接定义它的角色。重复名称、缺少引用及具体查询可达的角色环都报错。

## 色带与保修交运

同一份快照还可带自造的 `ribbons`（格点、字牌压印、见证孔）与 `warranty`（案号、收到的盒、许可样条、脚本步骤）。程序只处理这些虚构记录，不接触任何设备。

```sh
python3 -m grantmap examples/warranty.json describe three-cell-roll --start 0 --end 2
python3 -m grantmap examples/warranty.json warranty recipients --category plain-mark
python3 -m grantmap examples/warranty.json warranty read-back case-normal
python3 -m grantmap examples/warranty.json warranty run
```

要点：

* **按历史读段**。一格可被打印多次；先前的痕迹不会被后一次抹掉。`describe` 的 `categories_actually_carried` 给出这段真正留过的全部类目，而 `categories_one_forward_pass_shows` 只模拟班末单向扫描——中段曾倒带打印时它会漏项。未拆封的空白备用带不带任何压印。
* **按实物认连续**。两个见证孔必须同在一根未剪断的原带片上，`attest_continuous` 才成立。剪断后两张端头照片不能拼成连续样；`cut_strip` 把孔留在各自实物片上。
* **按交运时有效的阅单范围签收件人**。`warranty recipients`/`deliver` 用 `--roster`（缺省即快照自身）解析各服务当下能读的类目，再按样条**实际携带**的类目取交集。只准读普通件的外站，就算只对着最后一两遍普通字，也读不了中段倒带留下的受限字。
* **资质不能被批准或改口替代**。`manufacturer_approval` 只作留档，从不单独授权寄件；把案子的“可取小段”资格改来改去也不够，必须真的剪出样条，且外站须在批准名单。
* **保修间只从实收盒读回**（`read_back`），客户凭案号取走真件（`fetch`）。`warranty run` 在同一进程里按 `steps` 演完整时序，可对预期拒绝写 `expect_error`（子串匹配）。

三种保证（连续全卷、单段剪样寄外站）与时序在 `warranty run` 中都有：正常案真正交出一件样；要求查看印头的内修顾客先取整卷会封卷，外站当天急需单段须等还卷；外站先剪端头则两孔分离，内修方随之失去连续资格。

许可过的样条会在剪单或交运前被保护：`permit` 记下案号占用的那片，别的案号既不能剪它也不能交付它，除非 `release` 先撤回。整卷交运时原带随内修方离盒并封卷（`sealed`），外站单段须 `return_roll` 放回原卷后才能继续；外站只剪端头，不能把两片端头拼成连续样。

运行测试：`python3 -m unittest discover -s tests`。

