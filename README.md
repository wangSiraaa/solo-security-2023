# Service Grant Map

本地的虚构服务权限清单。程序解析一份 JSON 快照，列出服务及负责组，或查询一个服务从直接角色和角色引用取得的权限。程序不接触任何外部服务。

运行需 Python 3.10 或更新版本，仅用标准库。

```sh
python3 -m grantmap examples/grants.json services
python3 -m grantmap examples/grants.json effective notifier
```

`revision` 是这份清单的版本标记。服务记录有 `name`、`owner` 和角色数组；角色的 `includes` 指向其它角色，`permissions` 列出 `scope`、`operation`。作用域名称和操作均是字面标识，程序不会调用这些操作。两条角色路径带来同一个权限时，查询只输出一个权限，列出所有直接定义它的角色。重复名称、缺少引用及具体查询可达的角色环都报错。
