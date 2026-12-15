const session=@@SESSION@@;
budgetUI.reset(session.board,false);
budgetUI.connect(sendTask,session.marketReady,session.sources);
openDesk(session.board,sendTask,{bound:true,archive:session.archive,name:session.name});
