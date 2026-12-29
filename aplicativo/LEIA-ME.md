# Aplicativo da KORA no computador

Abre a KORA deste computador (não o site) em janela própria. O servidor liga sozinho, só em `127.0.0.1`, e desliga quando a janela fecha.

- **Abrir:** `.venv\Scripts\pythonw.exe aplicativo\iniciador.py`, na pasta do projeto.
- **Criar o atalho** na Área de Trabalho e no Menu Iniciar: `powershell -ExecutionPolicy Bypass -File aplicativo\atalhos.ps1`. Para tirar: o mesmo, com `-Desfazer`.
- **Chamar a janela** de qualquer programa: `Ctrl+Alt+K`. Abrir de novo pelo atalho também só traz a janela.
- **Avisos do Windows:** ligue o sino no alto da tela, uma vez. Eles chegam quando a resposta ou a tarefa de um agente termina com a janela fora de foco, sem mostrar o conteúdo.
- **Escritório 3D:** o botão "Escritório", no alto, mostra o escritório na mesma janela; a conversa fica em uma coluna ao lado, para escrever, falar e responder os pedidos sem sair dali. "Conversa ao lado" (ou `Ctrl+B`) recolhe e abre a coluna, e a escolha fica guardada. Em janela com menos de 960 px, aparece um de cada vez. Para voltar à tela cheia: o mesmo botão ou `Esc`. Ele precisa estar ligado à parte (porta 8050): a KORA não o liga sozinha.

A primeira abertura pede a senha da KORA. Ela e as permissões ficam em `%LOCALAPPDATA%\KORA\janela`, um perfil do Edge separado do seu. São guardadas por endereço: se a porta 8123 estiver ocupada, a KORA usa a seguinte e pede a senha de novo.

Fechar a janela interrompe a tarefa que um agente estiver fazendo.

- `iniciador.py`: cópia única, porta, servidor e janela. Não lê o `.env`.
- `servidor.py`: a KORA, recusando pedidos que não vieram da própria tela.
- `tela/`: os botões, a moldura do escritório e a conversa ao lado dela. Só o aplicativo entrega esses arquivos; o site não os tem.
- `windows.py`: as chamadas ao Windows.
