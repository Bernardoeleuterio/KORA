# Aplicativo da KORA no computador

Abre a KORA deste computador (não o site) em janela própria. O servidor liga sozinho, só em `127.0.0.1`, e desliga quando a janela fecha, a não ser que você escolha o contrário (veja "Com a janela fechada").

- **Abrir:** `.venv\Scripts\pythonw.exe aplicativo\iniciador.py`, na pasta do projeto.
- **Instalar, desinstalar e ligar com o Windows:** dois cliques em `Instalar KORA.cmd` (veja "Instalar").
- **Chamar a janela** de qualquer programa: `Ctrl+Alt+K`. Abrir de novo pelo atalho também só traz a janela.
- **Avisos do Windows:** ligue o sino no alto da tela, uma vez. Eles chegam quando a resposta ou a tarefa de um agente termina com a janela fora de foco, sem mostrar o conteúdo.
- **Escritório 3D:** o botão "Escritório", no alto, mostra o escritório na mesma janela; a conversa fica em uma coluna ao lado, para escrever, falar e responder os pedidos sem sair dali. "Conversa ao lado" (ou `Ctrl+B`) recolhe e abre a coluna, e a escolha fica guardada. Em janela com menos de 960 px, aparece um de cada vez. Para voltar à tela cheia: o mesmo botão ou `Esc`. Ele precisa estar ligado à parte (porta 8050): a KORA não o liga sozinha.
- **Quem pensa pela KORA:** o botão ao lado de "Conectada" troca entre Claude, Antigravity e Gemini, só neste computador e a partir da próxima mensagem. O Claude usa o Claude Code instalado aqui, com o login e o plano do dono, e fica apagado até existir `KORA_CEREBRO_CLAUDE=sim` no `.env`. O Antigravity está em espera. Se o Claude falhar, a KORA avisa e o Gemini responde, sem repetir o que já foi feito. Fotos, resumos, pesquisa na web e busca nas notas continuam com o Gemini. A escolha fica em `%LOCALAPPDATA%\KORA\cerebro.json`.
- **O Claude aberto:** com o Claude escolhido, o programa dele abre junto com a KORA, sem mandar nada, e fica esperando a próxima mensagem. Fecha sozinho depois de 10 minutos parado, ao trocar de cérebro ou modelo e ao fechar a janela (com o segundo plano ligado, até uns 20 segundos depois de fechar, ou ao terminar a resposta em andamento; a mensagem seguinte o abre de novo). Depois de ler notas ou agenda, a KORA o troca por um novo, para o que foi lido não ficar na lembrança dele. As ferramentas só funcionam durante uma resposta, e sempre pela KORA.

## Instalar

Dois cliques em `aplicativo\Instalar KORA.cmd` abrem um menu. Ele mostra o plano e só age se você digitar "sim". Não pede administrador e não mexe no registro do Windows. Precisa do Python 3.13 (python.org).

- **Caminho com `%`:** a pasta da KORA não pode ter esse sinal no caminho; o instalador recusa antes de criar qualquer coisa.
- **Instalar:** cria o ambiente Python em `.venv`, baixa as bibliotecas de `requirements.txt` do pypi.org e põe os atalhos na Área de Trabalho e no Menu Iniciar. O que já existe fica como está.
- **Só mostrar:** a opção 5, ou `py -3 aplicativo\instalar.py instalar --simular`. `--simular` vale para todas as ações.
- **Ligar com o Windows:** é outra escolha, desligada. Põe um atalho na pasta Inicializar, que liga a KORA só com o ícone perto do relógio. Sem "Continuar ligada e me avisar" escolhido, ele não faz nada.
- **Desinstalar:** com a KORA fechada, tira só o que o instalador criou, anotado em `%LOCALAPPDATA%\KORA\instalacao.json`. Ficam a pasta da KORA, o `.env`, as notas, as suas escolhas e a senha guardada na janela.
- **Atalhos feitos antes do instalador** ficam: tire com `powershell -ExecutionPolicy Bypass -File aplicativo\atalhos.ps1 -Desfazer`.

## Com a janela fechada

Vem desligado. Para ligar: o botão de monitor, no alto da tela, e "Continuar ligada e me avisar". Para desligar: a mesma caixa, ou o botão direito no ícone da KORA perto do relógio do Windows. Se o ícone não aparecer, procure na setinha "^". Se o Windows recusar o ícone por 1 minuto e não houver janela, a KORA abre a janela, uma vez só; se você a fechar e o ícone continuar recusado, ou se nem a janela abrir, ela fecha.

- **Avisos:** uns 10 minutos antes de um compromisso, quando um agente termina e quando o resumo da manhã está pronto. O texto não diz o assunto, porque pode aparecer na tela bloqueada. Clicar abre a janela.
- **Silêncio:** nada das 22h às 7h. O que terminou de noite é avisado às 7h. Se você pediu à KORA para silenciar os lembretes por um tempo, o agente e o resumo também esperam; compromisso avisa mesmo assim.
- **Sem repetir:** o que já foi avisado fica em `%LOCALAPPDATA%\KORA\avisos-feitos.json`, em código, sem o título. Com isto ligado, a página não avisa pelo Windows a mesma coisa: ela mostra só a faixa.
- **O seu "sim":** nada é confirmado sozinho. O que precisa de resposta espera você abrir a janela.
- **Internet:** a agenda é relida a cada 5 minutos, fora do silêncio. O Gemini não é chamado.
- **Computador desligado ou dormindo:** nenhum aviso.

A escolha fica em `%LOCALAPPDATA%\KORA\segundo-plano.json`.

### "Ei, Cora" com a janela fechada

**Ainda não funciona: falta escolher o detector.** A opção aparece apagada na tela, e nada abre o microfone. O resto está pronto e testado com microfone e detector falsos:

- só escuta com a janela fechada, com "Continuar ligada" e com esta opção ligada;
- o ícone perto do relógio ganha uma bola vermelha antes de o microfone abrir, e só a perde depois de ele fechar. Se o Windows não mostrar o ícone, ela não escuta;
- o som é conferido na memória, aqui no computador, e jogado fora; nada vai para o disco nem para a internet;
- ouvido o nome, o microfone é solto, a janela abre e a conversa por voz começa. Dali em diante vale o de sempre: quem transforma a voz em texto é o serviço do Edge, pela internet;
- para parar: a caixa na tela ou o botão direito no ícone.

O que foi estudado (29/12/2026):

| Opção | Baixar | Licença | Contra |
| --- | --- | --- | --- |
| Vosk, com o modelo pequeno de português | 14 MB (`pypi.org/project/vosk`) + 31 MB (`alphacephei.com/vosk/models`) | Apache 2.0 | perto de 300 MB de memória, segundo o site; sem versão nova desde 2022; é preciso testar se conhece "Cora" |
| Modelo pequeno treinado só para o nome (livekit-wakeword ou openWakeWord) | uns poucos MB no uso; cerca de 4 GB para treinar | Apache 2.0 no código; os modelos prontos do openWakeWord proíbem uso comercial | treinar pede placa de vídeo e, no livekit, conta na nuvem |
| Reconhecedor do próprio Windows 11 | nada: o de português já vem com o idioma | do Windows | a Microsoft só o permite a aplicativos empacotados e assinados (MSIX), e a KORA não é um |
| Porcupine | biblioteca e chave | paga | o plano grátis acabou em 30/06/2026, segundo relato de usuário |

Para ligar um detector: uma função em `ouvido.PREPARAR` que devolva o microfone e o detector.

## Outros detalhes

A primeira abertura pede a senha da KORA. Ela e as permissões ficam em `%LOCALAPPDATA%\KORA\janela`, um perfil do Edge separado do seu. São guardadas por endereço: se a porta 8123 estiver ocupada, a KORA usa a seguinte e pede a senha de novo.

Fechar a janela interrompe a tarefa que um agente estiver fazendo, menos com "Continuar ligada" escolhido.

- `iniciador.py`: cópia única, porta, servidor, janela e segundo plano. Não lê o `.env`.
- `escolhas.py`: o que você escolheu para a janela fechada. `avisos.py`: o que avisar e quando. `segundo_plano.py`: as rotas dos dois.
- `ouvido.py`: a espera pelo "Ei, Cora", ainda sem detector.
- `bandeja.py`: o ícone perto do relógio e os avisos do Windows.
- `servidor.py`: a KORA, recusando pedidos que não vieram da própria tela.
- `tela/`: os botões, a moldura do escritório, a conversa ao lado dela, a escolha do cérebro e a da janela fechada. Só o aplicativo entrega esses arquivos; o site não os tem.
- `windows.py`: as chamadas ao Windows.
- `instalar.py`: o instalador; `atalhos.ps1` cria e tira os atalhos para ele.
