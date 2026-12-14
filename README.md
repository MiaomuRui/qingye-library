# 青叶书房图书管理系统

课程版基于 [Tindalos-ik/bookmgr](https://github.com/Tindalos-ik/bookmgr/tree/0d6632b125f03f40b4ad7dea0448941253242acf) 开发，保留图书检索、收藏与 TXT 下载，增加实体馆藏、借还预约、逾期结算、在线阅读、馆务报表和数据库实验。

首次在 Windows 运行时，请先按[前后端接入说明](docs/前后端接入说明.md)准备 Python、uv、Node.js 和 MySQL，参考 `backend/.env.example` 配置本机 `backend/.env` 并安装依赖。请勿提交本机配置、登录密码或上传的图书附件。

双击 `start-demo.cmd` 打开课程版。读者使用 <http://127.0.0.1:5188/>，馆员和管理员使用 <http://127.0.0.1:5188/admin/login>。初始登录密码保存在本机 `backend/.local/accounts.json`。

- [课程演示](docs/课程演示.md) 包含借还、预约、缴费、阅读和实验操作。
- [前后端接入说明](docs/前后端接入说明.md) 包含依赖安装、数据库配置和测试命令。
- [文件下载](docs/文件下载.md) 说明附件读取与保存。

课程版只使用本机 `qingye_course_demo`。原四表库需单独评估升级，课程启动器不会修改原库。使用 `stop-demo.cmd` 关闭课程版网页服务。
