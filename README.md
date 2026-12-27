# Python Docker 镜像（pip3 + Web 远程访问）

## 功能
- Python 3.12 + pip3，`requirements.txt` 里的包构建时自动安装
- Web 服务监听 `0.0.0.0:$PORT`（DeployVera 自动注入 PORT）
- `GET /` 状态页，`GET /api/status` 状态 JSON，`GET /api/pip/list` 已装包列表
- `POST /api/pip/install` 远程装包，必须带请求头 `X-Admin-Token`

## 部署到 DeployVera
1. 把本目录推到 GitHub 公开仓库（或连 GitHub 选私有仓库）
2. DeployVera 控制台 → Create project → 粘贴仓库 URL，Dockerfile 路径留空
3. 环境变量里加 `ADMIN_TOKEN` = 你自己设的一串随机字符（不要发给任何人）
4. 部署完成后访问 `https://你的应用.apps.deployvera.com/`

## 远程装包示例
```bash
curl -X POST https://你的应用.apps.deployvera.com/api/pip/install \
  -H "X-Admin-Token: 你的令牌" \
  -H "Content-Type: application/json" \
  -d '{"packages":["flask","pandas"]}'
```
注意：DeployVera 免费版没有持久卷，运行时装的包在重新部署/重启后会消失。
长期依赖请写进 `requirements.txt` 再重新部署。

## 本地运行
```bash
docker build -t python-web .
docker run -p 8000:8000 -e ADMIN_TOKEN=改成你的令牌 python-web
```
