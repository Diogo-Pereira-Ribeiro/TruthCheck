# TruthCheck

Sistema distribuído para análise da credibilidade de notícias. O projeto inclui um website, uma API, PostgreSQL, RabbitMQ e três Workers que processam as análises.

## 1. Requisitos

Para executar o projeto em Windows 10/11, instala:

- [Git](https://git-scm.com/downloads)
- [Docker Desktop](https://www.docker.com/products/docker-desktop/)
- [Visual Studio Code](https://code.visualstudio.com/) (opcional, recomendado)

No Docker Desktop, confirma que o motor está iniciado e que a integração com WSL 2 está ativa.

Não precisas de instalar Python, Node.js, PostgreSQL ou RabbitMQ no computador. O Docker executa esses serviços em contentores.

## 2. Transferir o projeto

Abre o PowerShell e executa:

```powershell
git clone https://github.com/Diogo-Pereira-Ribeiro/TruthCheck.git
cd TruthCheck
```

Se já tens a pasta do projeto, entra nessa pasta:

```powershell
cd caminho\para\TruthCheck
```

## 3. Configurar as variáveis de ambiente

Na raiz do projeto, copia o ficheiro de exemplo:

```powershell
Copy-Item .env.example .env
```

Abre o ficheiro `.env` e acrescenta as chaves das APIs externas:

```env
TAVILY_API_KEY=COLOCA_A_TUA_CHAVE_TAVILY
GEMINI_API_KEY=COLOCA_A_TUA_CHAVE_GEMINI
```

Obtém as chaves nos respetivos serviços:

- Tavily: https://tavily.com/
- Google AI Studio: https://aistudio.google.com/apikey

O ficheiro `.env.example` já contém os valores locais de desenvolvimento para PostgreSQL e RabbitMQ. Mantém os nomes das variáveis. Não partilhes o ficheiro `.env` nem publiques as tuas chaves no GitHub.

## 4. Iniciar o TruthCheck

Confirma que o Docker Desktop está iniciado. Na raiz do projeto, executa:

```powershell
docker compose up -d --build
```

Na primeira execução, o Docker descarrega as imagens necessárias e constrói o backend, o frontend e os Workers. Este processo demora alguns minutos.

Confirma que os serviços estão ativos:

```powershell
docker compose ps
```

Deverás encontrar estes serviços:

- `postgres`: base de dados PostgreSQL.
- `rabbitmq`: sistema de filas de mensagens.
- `backend`: API FastAPI.
- `frontend`: website.
- `worker1`, `worker2` e `worker3`: processamento das análises.

Se algum serviço não arrancar, consulta os logs:

```powershell
docker compose logs --tail=100
```

Para consultar os logs dos Workers:

```powershell
docker compose logs -f worker1 worker2 worker3
```

## 5. Abrir a aplicação

Com os contentores ativos, abre:

| Serviço | Endereço |
|---|---|
| Website | http://localhost:3000 |
| API | http://localhost:8001 |
| Documentação da API | http://localhost:8001/docs |
| RabbitMQ Management | http://localhost:15672 |

Credenciais locais do RabbitMQ:

- Utilizador: `truthcheck`
- Palavra-passe: `change_me_local`

As credenciais PostgreSQL também são definidas no ficheiro `.env`. Os serviços internos comunicam entre si através da rede Docker, por isso não alteres os nomes dos serviços no `docker-compose.yml`.

## 6. Utilizar o sistema

1. Abre http://localhost:3000.
2. Introduz o URL de uma notícia.
3. Seleciona o idioma.
4. Submete a análise.
5. Aguarda que os Workers terminem.
6. Consulta a pontuação global e os detalhes de cada Worker.

O backend recebe o pedido, guarda a análise na base de dados e envia tarefas para as filas RabbitMQ. Os Workers processam as tarefas e guardam os resultados no PostgreSQL.

## 7. Comandos úteis

Executar ou atualizar os serviços:

```powershell
docker compose up -d --build
```

Ver o estado dos contentores:

```powershell
docker compose ps
```

Ver todos os logs em tempo real:

```powershell
docker compose logs -f
```

Ver os logs de um serviço:

```powershell
docker compose logs -f worker1
```

Reiniciar os serviços:

```powershell
docker compose restart
```

Parar os serviços:

```powershell
docker compose down
```

O comando `docker compose down` preserva os dados da base de dados no volume Docker. **Não uses `docker compose down -v`**, porque esse comando apaga os volumes e os dados guardados.

## 8. Problemas frequentes

**O Docker indica que não consegue ligar ao daemon**

Abre o Docker Desktop e espera até indicar que está em execução. Depois repete o comando.

**Um Worker termina ou reinicia**

Consulta os logs desse Worker. Confirma também se as chaves `TAVILY_API_KEY` e `GEMINI_API_KEY` estão definidas no ficheiro `.env`.

**A porta já está em utilização**

Fecha a aplicação que está a ocupar a porta ou altera a porta do lado esquerdo no mapeamento correspondente do `docker-compose.yml`.

**Alterei o código e quero reconstruir um serviço**

```powershell
docker compose up -d --build nome_do_servico
```

Exemplo:

```powershell
docker compose up -d --build backend
```

## 9. Extensão do navegador

A pasta da extensão Chrome/Edge não está incluída na versão atual do repositório GitHub. Para instalar a extensão noutro computador, os respetivos ficheiros têm de estar incluídos no projeto.

Quando a pasta `extension` estiver disponível:

1. Abre Chrome ou Edge.
2. Acede a `chrome://extensions` ou `edge://extensions`.
3. Ativa o modo de programador.
4. Escolhe **Carregar expandida**.
5. Seleciona a pasta `extension`.
